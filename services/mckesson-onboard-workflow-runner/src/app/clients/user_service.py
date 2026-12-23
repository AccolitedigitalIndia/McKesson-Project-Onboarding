"""user-service: the customer tenant and the primary contact."""

from __future__ import annotations

import uuid
from collections.abc import Iterable
from dataclasses import dataclass

from app.clients.base import ServiceClient
from app.errors import ApiError


@dataclass(frozen=True)
class TenantResult:
    tenant_uid: uuid.UUID
    created: bool


@dataclass(frozen=True)
class ContactResult:
    user_uid: uuid.UUID
    outcome: str  # created | member_added | corrected | unchanged
    is_primary: bool


@dataclass(frozen=True)
class PrimaryUsers:
    user_uids: list[uuid.UUID]
    member_count: int


@dataclass(frozen=True)
class StaffInTenant:
    """What user-service says about a user in a tenant, to decide whether they may own a case."""

    active_internal: bool
    member: bool
    roles: list[str]

    @property
    def may_work(self) -> bool:
        """An active staff member who belongs to the tenant (roles are checked on top)."""
        return self.active_internal and self.member

    def may_own(self, role: str | None = None) -> bool:
        """May own a case: active staff in the tenant with a role (the named one, when given)."""
        if not self.may_work:
            return False
        return role in self.roles if role else bool(self.roles)


class UserServiceClient(ServiceClient):
    service = "user-service"

    async def create_tenant(
        self, *, tenant_code: str, name: str, salesforce_account_id: str
    ) -> TenantResult:
        response = await self._call_required(
            "create_tenant",
            "POST",
            "/tenant",
            json={
                "tenant_code": tenant_code,
                "name": name,
                "salesforce_account_id": salesforce_account_id,
            },
        )
        body = response.json()
        return TenantResult(uuid.UUID(body["tenant_uid"]), bool(body["created"]))

    async def primary_contact(
        self,
        tenant_uid: uuid.UUID,
        *,
        email: str,
        first_name: str | None = None,
        last_name: str | None = None,
        current_user_uid: uuid.UUID | None = None,
    ) -> ContactResult:
        body: dict[str, object] = {"email": email}
        if first_name:
            body["first_name"] = first_name
        if last_name:
            body["last_name"] = last_name
        if current_user_uid is not None:
            body["current_user_uid"] = str(current_user_uid)
        response = await self._call_required(
            "primary_contact", "PUT", f"/tenants/{tenant_uid}/primary-contact", json=body
        )
        out = response.json()
        return ContactResult(uuid.UUID(out["user_uid"]), out["outcome"], bool(out["is_primary"]))

    async def staff_in_tenant(
        self, tenant_uid: uuid.UUID, user_uid: uuid.UUID
    ) -> StaffInTenant | None:
        """Whether the user is an active staff member of the tenant and the roles they hold;
        ``None`` when there is no such user."""
        try:
            response = await self._call_required(
                "staff_in_tenant", "GET", f"/tenants/{tenant_uid}/staff/{user_uid}"
            )
        except ApiError as refused:
            if refused.code == "user_not_found":
                return None
            raise
        out = response.json()
        return StaffInTenant(
            bool(out["active_internal"]), bool(out["member"]), [str(r) for r in out["roles"]]
        )

    async def primary_users(self, tenant_uid: uuid.UUID) -> PrimaryUsers:
        response = await self._call_required(
            "primary_users", "GET", f"/tenants/{tenant_uid}/primary-users"
        )
        out = response.json()
        return PrimaryUsers([uuid.UUID(u) for u in out["user_uids"]], int(out["member_count"]))


async def staff_in_pool(
    users: UserServiceClient,
    tenant_uids: Iterable[uuid.UUID],
    user_uid: uuid.UUID,
    role: str | None = None,
) -> StaffInTenant | None:
    """The user's standing in the first tenant of the pool where they may own a case (with
    ``role``, when given); failing that, in the first tenant where they are active staff, so the
    caller can tell "wrong role" from "not staff here". ``None``: no such user.

    The pool is the case's own tenant and, for a McKesson Team Lead's pick, the McKesson tenant
    (``owner_pool_tenants`` / ``owner_qualifying_tenants``); the order is the order asked."""
    found: StaffInTenant | None = None
    for tenant_uid in tenant_uids:
        staff = await users.staff_in_tenant(tenant_uid, user_uid)
        if staff is None:
            return None  # no such user: the same answer for every tenant
        if staff.may_own(role):
            return staff
        if found is None or (staff.may_work and not found.may_work):
            found = staff
    return found
