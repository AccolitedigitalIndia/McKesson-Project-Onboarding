"""user-service: the customer tenant and the primary contact."""

from __future__ import annotations

import uuid
from dataclasses import dataclass

from app.clients.base import ServiceClient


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

    async def other_holders_of_email(self, email: str, tenant_uid: uuid.UUID) -> int:
        """How many users hold this address besides the case's own contact. The case's contact is
        the user whose only tenant is this one; a user that also belongs to another tenant (or to
        none of ours) already has an account, so the address is taken. The address goes in the
        body, never the URL (it would reach access logs and traces)."""
        response = await self._call_required(
            "email_holders", "POST", "/users/email-holders", json={"email": email.strip()}
        )
        wanted = str(tenant_uid)
        holders = response.json()["holders"]
        return sum(1 for h in holders if [str(t) for t in h["tenant_uids"]] != [wanted])

    async def primary_users(self, tenant_uid: uuid.UUID) -> PrimaryUsers:
        response = await self._call_required(
            "primary_users", "GET", f"/tenants/{tenant_uid}/primary-users"
        )
        out = response.json()
        return PrimaryUsers([uuid.UUID(u) for u in out["user_uids"]], int(out["member_count"]))
