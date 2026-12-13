"""POST /users and GET /users/{uid} against a real, migrated PostgreSQL database."""

from __future__ import annotations

import uuid
from collections.abc import Awaitable, Callable

import httpx
from mckesson_db import PROVIDER_SOLUTIONS_TENANT_UID

NewTenant = Callable[..., Awaitable[str]]
INTERNAL = str(PROVIDER_SOLUTIONS_TENANT_UID)  # where new staff are placed


def internal(email: str = "staff@mckesson.com") -> dict[str, str]:
    return {"user_type": "internal", "email": email, "display_name": "Staff"}


def external(tenant: str, email: str = "buyer@acme.com") -> dict[str, str]:
    return {"user_type": "external", "tenant_uid": tenant, "email": email, "display_name": "Buyer"}


async def test_create_internal_defaults_to_provider_solutions_tenant(
    client: httpx.AsyncClient,
) -> None:
    response = await client.post("/users", json=internal())
    assert response.status_code == 201
    body = response.json()
    assert body["tenant_uids"] == [INTERNAL]
    assert "tenant_uid" not in body
    assert body["status"] == "active"
    assert body["addon_info"] is None


async def test_create_external_creates_pending_addon_info(
    client: httpx.AsyncClient, new_tenant: NewTenant
) -> None:
    tenant = await new_tenant()
    response = await client.post("/users", json=external(tenant))
    assert response.status_code == 201
    addon = response.json()["addon_info"]
    assert addon["sync_state"] == "pending"
    assert addon["okta_login"] == "buyer@acme.com"
    fetched = await client.get(f"/users/{response.json()['uid']}")
    assert fetched.json()["addon_info"]["sync_state"] == "pending"


async def test_create_external_on_internal_tenant_is_422(client: httpx.AsyncClient) -> None:
    response = await client.post("/users", json=external(INTERNAL))
    assert response.status_code == 422
    assert response.json()["code"] == "tenant_mismatch"


async def test_create_internal_on_other_tenant_is_422(
    client: httpx.AsyncClient, new_tenant: NewTenant
) -> None:
    body = {**internal(), "tenant_uid": await new_tenant()}
    response = await client.post("/users", json=body)
    assert response.status_code == 422
    assert response.json()["code"] == "tenant_mismatch"


async def test_create_unknown_tenant_is_422(client: httpx.AsyncClient) -> None:
    response = await client.post("/users", json=external(str(uuid.uuid4())))
    assert response.status_code == 422
    assert response.json()["code"] == "tenant_mismatch"


async def test_created_by_set_from_actor_header(client: httpx.AsyncClient) -> None:
    actor = (await client.post("/users", json=internal("actor@mckesson.com"))).json()["uid"]
    response = await client.post(
        "/users", json=internal("new@mckesson.com"), headers={"X-Actor-Uid": actor}
    )
    assert response.json()["created_by"] == actor
    assert response.json()["updated_by"] == actor


async def test_unknown_actor_is_422(client: httpx.AsyncClient) -> None:
    response = await client.post(
        "/users", json=internal(), headers={"X-Actor-Uid": str(uuid.uuid4())}
    )
    assert response.status_code == 422
    assert response.json()["code"] == "invalid_actor"


async def test_email_roundtrip_and_trimmed(client: httpx.AsyncClient) -> None:
    created = await client.post("/users", json=internal("  Mixed.Case@mckesson.com "))
    assert created.json()["email"] == "Mixed.Case@mckesson.com"
    fetched = await client.get(f"/users/{created.json()['uid']}")
    assert fetched.json() == created.json()


async def test_response_has_no_sync_error(client: httpx.AsyncClient, new_tenant: NewTenant) -> None:
    response = await client.post("/users", json=external(await new_tenant()))
    assert "sync_error" not in response.json()["addon_info"]


async def test_session_usable_after_constraint_error(client: httpx.AsyncClient) -> None:
    bad = await client.post("/users", json=external(INTERNAL))
    assert bad.status_code == 422
    good = await client.post("/users", json=internal())
    assert good.status_code == 201


async def test_ready_is_200_when_the_database_answers(client: httpx.AsyncClient) -> None:
    response = await client.get("/ready")
    assert response.status_code == 200
    assert response.json() == {"status": "ready"}


async def test_create_external_as_invited(client: httpx.AsyncClient, new_tenant: NewTenant) -> None:
    tenant = await new_tenant()
    response = await client.post("/users", json={**external(tenant), "status": "invited"})
    assert response.status_code == 201
    assert response.json()["status"] == "invited"


async def test_a_second_external_user_with_the_same_email_is_409(
    client: httpx.AsyncClient, new_tenant: NewTenant
) -> None:
    tenant = await new_tenant()
    assert (await client.post("/users", json=external(tenant, "Dup@acme.com"))).status_code == 201
    again = await client.post("/users", json=external(tenant, "dup@ACME.com"))
    assert again.status_code == 409
    assert again.json()["code"] == "email_conflict"
