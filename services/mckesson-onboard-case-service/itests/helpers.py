"""Small helpers shared by the integration tests."""

from __future__ import annotations

import uuid
from typing import Any

import httpx

ADDRESS = {"line1": "1 Main St", "city": "Dayton", "state": "OH", "zip": "45402"}


def opportunity() -> str:
    return "006" + uuid.uuid4().hex[:12].upper()


def sf_id() -> str:
    return "001" + uuid.uuid4().hex[:12].upper()


async def make_case(
    client: httpx.AsyncClient, tenant: uuid.UUID, opp: str | None = None
) -> dict[str, Any]:
    response = await client.post(
        "/cases",
        json={
            "tenant_uid": str(tenant),
            "opportunity_id": opp or opportunity(),
            "customer_type": "gpo",
        },
    )
    assert response.status_code == 201, response.text
    return response.json()  # type: ignore[no-any-return]


def parent(salesforce_id: str | None = None, **extra: Any) -> dict[str, Any]:
    return {
        "key": "parent",
        "name": "Patel Ophthalmology",
        "salesforce_id": salesforce_id or sf_id(),
        **extra,
    }


def site(key: str = "site_1", salesforce_id: str | None = None, **extra: Any) -> dict[str, Any]:
    return {
        "key": key,
        "name": key.title(),
        "parent": "parent",
        "salesforce_id": salesforce_id or sf_id(),
        **extra,
    }
