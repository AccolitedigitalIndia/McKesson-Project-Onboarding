from __future__ import annotations

from collections.abc import Awaitable, Callable

import httpx

from tests.integration.test_create_get import external, internal

NewTenant = Callable[..., Awaitable[str]]


async def create(client: httpx.AsyncClient, body: dict[str, str]) -> dict[str, object]:
    return (await client.post("/users", json=body)).json()  # type: ignore[no-any-return]


async def test_patch_changes_fields_and_updated_by(client: httpx.AsyncClient) -> None:
    actor = (await create(client, internal("actor@mckesson.com")))["uid"]
    user = await create(client, internal())
    response = await client.patch(
        f"/users/{user['uid']}",
        json={"display_name": "Renamed", "email": "new@mckesson.com"},
        headers={"X-Actor-Uid": str(actor)},
    )
    body = response.json()
    assert response.status_code == 200
    assert (body["display_name"], body["email"]) == ("Renamed", "new@mckesson.com")
    assert body["updated_by"] == str(actor)
    assert body["created_by"] is None


async def test_patch_without_actor_keeps_updated_by(client: httpx.AsyncClient) -> None:
    actor = (await create(client, internal("actor@mckesson.com")))["uid"]
    user = (
        await client.post("/users", json=internal(), headers={"X-Actor-Uid": str(actor)})
    ).json()
    body = (await client.patch(f"/users/{user['uid']}", json={"display_name": "B"})).json()
    assert body["updated_by"] == str(actor)


async def test_patch_moves_updated_at_not_created_at(client: httpx.AsyncClient) -> None:
    user = await create(client, internal())
    body = (await client.patch(f"/users/{user['uid']}", json={"display_name": "B"})).json()
    assert body["created_at"] == user["created_at"]
    assert body["updated_at"] > user["updated_at"]


async def test_patch_email_to_existing_internal_email_is_409(client: httpx.AsyncClient) -> None:
    """Staff are matched by email at sign-in (migration 0008), so internal emails are unique."""
    await create(client, internal("same@mckesson.com"))
    other = await create(client, internal("other@mckesson.com"))
    response = await client.patch(f"/users/{other['uid']}", json={"email": "same@mckesson.com"})
    assert response.status_code == 409
    assert response.json()["code"] == "email_conflict"


async def test_delete_sets_disabled_and_keeps_row(client: httpx.AsyncClient) -> None:
    user = await create(client, internal())
    assert (await client.delete(f"/users/{user['uid']}")).status_code == 204
    fetched = await client.get(f"/users/{user['uid']}")
    assert fetched.status_code == 200
    assert fetched.json()["status"] == "disabled"


async def test_delete_twice_is_204_both_times(client: httpx.AsyncClient) -> None:
    user = await create(client, internal())
    assert (await client.delete(f"/users/{user['uid']}")).status_code == 204
    assert (await client.delete(f"/users/{user['uid']}")).status_code == 204


async def test_enable_restores_active(client: httpx.AsyncClient) -> None:
    user = await create(client, internal())
    await client.delete(f"/users/{user['uid']}")
    response = await client.post(f"/users/{user['uid']}/enable")
    assert response.status_code == 200
    assert response.json()["status"] == "active"


async def test_disabled_user_is_listed_as_disabled(
    client: httpx.AsyncClient, new_tenant: NewTenant
) -> None:
    tenant = await new_tenant()
    user = await create(client, external(tenant))
    await client.delete(f"/users/{user['uid']}")
    body = (await client.get("/users", params={"tenant_uid": tenant, "status": "disabled"})).json()
    assert [u["uid"] for u in body["items"]] == [user["uid"]]


async def test_delete_keeps_addon_info(client: httpx.AsyncClient, new_tenant: NewTenant) -> None:
    user = await create(client, external(await new_tenant()))
    await client.delete(f"/users/{user['uid']}")
    fetched = (await client.get(f"/users/{user['uid']}")).json()
    assert fetched["addon_info"]["sync_state"] == "pending"


async def test_patch_status_via_patch_works(client: httpx.AsyncClient) -> None:
    user = await create(client, internal())
    response = await client.patch(f"/users/{user['uid']}", json={"status": "disabled"})
    assert response.json()["status"] == "disabled"


async def test_patch_null_field_is_422_not_500(client: httpx.AsyncClient) -> None:
    user = await create(client, internal())
    for field in ("email", "display_name", "status"):
        response = await client.patch(f"/users/{user['uid']}", json={field: None})
        assert response.status_code == 422, field


async def test_patch_email_follows_pending_okta_login(
    client: httpx.AsyncClient, new_tenant: NewTenant
) -> None:
    user = await create(client, external(await new_tenant()))
    body = (await client.patch(f"/users/{user['uid']}", json={"email": "fixed@acme.com"})).json()
    assert body["addon_info"]["okta_login"] == "fixed@acme.com"


async def test_patch_email_keeps_okta_login_once_synced(
    client: httpx.AsyncClient, new_tenant: NewTenant, database_url: str
) -> None:
    from mckesson_db import normalize_url
    from sqlalchemy import text
    from sqlalchemy.ext.asyncio import create_async_engine

    user = await create(client, external(await new_tenant()))
    engine = create_async_engine(normalize_url(database_url))
    async with engine.begin() as conn:
        await conn.execute(
            text("UPDATE onboard.user_addon_info SET sync_state = 'synced' WHERE user_uid = :u"),
            {"u": user["uid"]},
        )
    await engine.dispose()
    body = (await client.patch(f"/users/{user['uid']}", json={"email": "new@acme.com"})).json()
    assert body["email"] == "new@acme.com"
    assert body["addon_info"]["okta_login"] == "buyer@acme.com"  # Okta already has the old one
