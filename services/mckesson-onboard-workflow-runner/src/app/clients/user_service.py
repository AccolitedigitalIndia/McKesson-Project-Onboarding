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
        response = await self._call(
            "create_tenant",
            "POST",
            "/tenants",
            json={
                "tenant_code": tenant_code,
                "name": name,
                "salesforce_account_id": salesforce_account_id,
            },
        )
        assert response is not None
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
        response = await self._call(
            "primary_contact", "PUT", f"/tenants/{tenant_uid}/primary-contact", json=body
        )
        assert response is not None
        out = response.json()
        return ContactResult(uuid.UUID(out["user_uid"]), out["outcome"], bool(out["is_primary"]))

    async def primary_users(self, tenant_uid: uuid.UUID) -> PrimaryUsers:
        response = await self._call("primary_users", "GET", f"/tenants/{tenant_uid}/primary-users")
        assert response is not None
        out = response.json()
        return PrimaryUsers([uuid.UUID(u) for u in out["user_uids"]], int(out["member_count"]))
