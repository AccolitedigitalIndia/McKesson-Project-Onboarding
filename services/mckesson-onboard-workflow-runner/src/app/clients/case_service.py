"""case-service: the onboarding case and what is recorded on it.

Bodies of the record routes are passed through as dicts: their shape is the service's
(``services/mckesson-onboard-case-service/README.md``), and the operation that calls builds them
from the start event."""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from typing import Any
from urllib.parse import quote

from app.clients.base import ServiceClient


@dataclass(frozen=True)
class CaseRef:
    case_uid: uuid.UUID
    tenant_uid: uuid.UUID
    created: bool = False
    primary_user_uid: uuid.UUID | None = None


def _ref(body: dict[str, Any], *, created: bool = False) -> CaseRef:
    primary = body.get("primary_user_uid")
    return CaseRef(
        uuid.UUID(body["case_uid"]),
        uuid.UUID(body["tenant_uid"]),
        bool(body.get("created", created)),
        uuid.UUID(primary) if primary else None,
    )


class CaseServiceClient(ServiceClient):
    service = "case-service"

    async def create_case(
        self, *, tenant_uid: uuid.UUID, opportunity_id: str, customer_type: str
    ) -> CaseRef:
        response = await self._call_required(
            "create_case",
            "POST",
            "/cases",
            json={
                "tenant_uid": str(tenant_uid),
                "opportunity_id": opportunity_id,
                "customer_type": customer_type,
            },
        )
        return _ref(response.json())

    async def case_by_opportunity(self, opportunity_id: str) -> CaseRef | None:
        response = await self._call(
            "case_by_opportunity",
            "GET",
            f"/cases/by-opportunity/{quote(opportunity_id, safe='')}",
            ok_404=True,
        )
        return _ref(response.json()) if response is not None else None

    async def get_case(self, case_uid: uuid.UUID) -> CaseRef | None:
        response = await self._call("get_case", "GET", f"/cases/{case_uid}", ok_404=True)
        return _ref(response.json()) if response is not None else None

    async def set_primary_user(self, case_uid: uuid.UUID, user_uid: uuid.UUID) -> None:
        await self._call(
            "set_primary_user",
            "PUT",
            f"/cases/{case_uid}/primary-user",
            json={"user_uid": str(user_uid)},
        )

    async def set_owner(self, case_uid: uuid.UUID, user_uid: uuid.UUID) -> uuid.UUID | None:
        """Give the case to the specialist. Returns the earlier owner, if there was one."""
        response = await self._call_required(
            "set_owner", "PUT", f"/cases/{case_uid}/owner", json={"user_uid": str(user_uid)}
        )
        earlier = response.json().get("previous_owner_user_uid")
        return uuid.UUID(earlier) if earlier else None

    async def put_accounts(self, case_uid: uuid.UUID, body: dict[str, Any]) -> None:
        await self._call("put_accounts", "PUT", f"/cases/{case_uid}/accounts", json=body)

    async def put_start_values(self, case_uid: uuid.UUID, body: dict[str, Any]) -> None:
        await self._call("put_start_values", "PUT", f"/cases/{case_uid}/start-values", json=body)

    async def put_identifiers(self, case_uid: uuid.UUID, body: dict[str, Any]) -> None:
        await self._call("put_identifiers", "PUT", f"/cases/{case_uid}/identifiers", json=body)

    async def put_external_refs(self, case_uid: uuid.UUID, body: dict[str, Any]) -> None:
        await self._call("put_external_refs", "PUT", f"/cases/{case_uid}/external-refs", json=body)

    async def init_workflow(self, case_uid: uuid.UUID) -> None:
        await self._call("init_workflow", "POST", f"/cases/{case_uid}/workflow/init")

    async def start_workflow(self, case_uid: uuid.UUID) -> None:
        await self._call("start_workflow", "POST", f"/cases/{case_uid}/workflow/start")

    async def validate_records(self, case_uid: uuid.UUID, body: dict[str, Any]) -> list[str]:
        response = await self._call_required(
            "validate_records", "POST", f"/cases/{case_uid}/records/validate", json=body
        )
        return [str(p) for p in response.json()["problems"]]
