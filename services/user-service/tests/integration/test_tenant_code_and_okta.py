"""Tenant by code, is_primary, and the Okta details update, against a real PostgreSQL database."""

from __future__ import annotations

import uuid
from collections.abc import Awaitable, Callable

import httpx

NewTenant = Callable[..., Awaitable[str]]


def external(email: str = "buyer@acme.com", **extra: object) -> dict[str, object]:
    return {"user_type": "external", "email": email, "display_name": "Buyer", **extra}


async def test_create_external_by_tenant_code_resolves_the_tenant(
    client: httpx.AsyncClient, new_tenant: NewTenant
) -> None:
    tenant = await new_tenant("ACME_CODE")
    response = await client.post("/users", json=external(tenant_code="ACME_CODE"))
    assert response.status_code == 201
    assert response.json()["tenant_uids"] == [tenant]


async def test_unknown_tenant_code_is_422(client: httpx.AsyncClient) -> None:
    response = await client.post("/users", json=external(tenant_code="NO_SUCH_TENANT"))
    assert response.status_code == 422
    assert response.json()["code"] == "tenant_not_found"


async def test_internal_tenant_code_is_422_for_an_external_user(client: httpx.AsyncClient) -> None:
    # The code exists, but an external user can never belong to the internal tenant.
    response = await client.post("/users", json=external(tenant_code="MCKESSON"))
    assert response.status_code == 422


async def test_is_primary_defaults_to_false_and_can_be_set(
    client: httpx.AsyncClient, new_tenant: NewTenant
) -> None:
    tenant = await new_tenant()
    plain = await client.post("/users", json=external(tenant_uid=tenant))
    primary = await client.post(
        "/users", json=external("owner@acme.com", tenant_uid=tenant, is_primary=True)
    )
    assert plain.json()["addon_info"]["is_primary"] is False
    assert primary.json()["addon_info"]["is_primary"] is True


async def test_update_okta_details_stores_id_and_status(
    client: httpx.AsyncClient, new_tenant: NewTenant
) -> None:
    created = await client.post("/users", json=external(tenant_uid=await new_tenant()))
    uid = created.json()["uid"]
    assert created.json()["addon_info"]["okta_user_id"] is None

    response = await client.patch(
        f"/users/{uid}/okta",
        json={
            "okta_user_id": "00uABC",
            "okta_status": "STAGED",
            "okta_created_at": "2026-11-23T10:00:00Z",
        },
    )

    assert response.status_code == 200
    addon = response.json()["addon_info"]
    assert addon["okta_user_id"] == "00uABC"
    assert addon["okta_status"] == "STAGED"
    assert addon["okta_created_at"] is not None
    assert addon["last_synced_at"] is not None
    assert addon["sync_state"] == "pending"  # only the first sign-in makes it `synced`


async def test_update_okta_details_changes_only_the_fields_sent(
    client: httpx.AsyncClient, new_tenant: NewTenant
) -> None:
    created = await client.post("/users", json=external(tenant_uid=await new_tenant()))
    uid = created.json()["uid"]
    await client.patch(
        f"/users/{uid}/okta", json={"okta_user_id": "00uABC", "okta_status": "STAGED"}
    )

    response = await client.patch(f"/users/{uid}/okta", json={"okta_status": "PROVISIONED"})

    addon = response.json()["addon_info"]
    assert addon["okta_user_id"] == "00uABC"
    assert addon["okta_status"] == "PROVISIONED"


async def test_the_same_okta_id_cannot_belong_to_two_users(
    client: httpx.AsyncClient, new_tenant: NewTenant
) -> None:
    tenant = await new_tenant()
    first = await client.post("/users", json=external("a@acme.com", tenant_uid=tenant))
    second = await client.post("/users", json=external("b@acme.com", tenant_uid=tenant))
    await client.patch(f"/users/{first.json()['uid']}/okta", json={"okta_user_id": "00uSAME"})

    response = await client.patch(
        f"/users/{second.json()['uid']}/okta", json={"okta_user_id": "00uSAME"}
    )

    assert response.status_code == 409
    assert response.json()["code"] == "okta_id_conflict"


async def test_update_okta_details_for_unknown_or_internal_user_is_404(
    client: httpx.AsyncClient,
) -> None:
    body = {"okta_status": "STAGED"}
    assert (await client.patch(f"/users/{uuid.uuid4()}/okta", json=body)).status_code == 404
    staff = await client.post(
        "/users", json={"user_type": "internal", "email": "s@mckesson.com", "display_name": "S"}
    )
    assert (await client.patch(f"/users/{staff.json()['uid']}/okta", json=body)).status_code == 404


async def test_update_okta_details_empty_body_is_422(client: httpx.AsyncClient) -> None:
    assert (await client.patch(f"/users/{uuid.uuid4()}/okta", json={})).status_code == 422
