"""POST /users/{uid}/invite: pending_approval -> invited, against a real database."""

from __future__ import annotations

from collections.abc import Awaitable, Callable

import httpx

from itests.test_create_get import external, internal

NewTenant = Callable[..., Awaitable[str]]


async def pending_contact(client: httpx.AsyncClient, tenant: str) -> str:
    """An external user as the onboarding records its contact: pending_approval."""
    created = (await client.post("/users", json=external(tenant))).json()
    patched = await client.patch(f"/users/{created['uid']}", json={"status": "pending_approval"})
    assert patched.status_code == 200 and patched.json()["status"] == "pending_approval"
    return str(created["uid"])


async def test_a_pending_contact_becomes_invited(
    client: httpx.AsyncClient, new_tenant: NewTenant
) -> None:
    uid = await pending_contact(client, await new_tenant())

    response = await client.post(f"/users/{uid}/invite")

    assert response.status_code == 200
    assert response.json()["status"] == "invited"
    assert (await client.get(f"/users/{uid}")).json()["status"] == "invited"


async def test_it_records_who_did_it(client: httpx.AsyncClient, new_tenant: NewTenant) -> None:
    actor = (await client.post("/users", json=internal("actor@mckesson.com"))).json()["uid"]
    uid = await pending_contact(client, await new_tenant())

    response = await client.post(f"/users/{uid}/invite", headers={"X-Actor-Uid": str(actor)})

    assert response.json()["updated_by"] == str(actor)


async def test_inviting_twice_is_a_200_and_writes_nothing(
    client: httpx.AsyncClient, new_tenant: NewTenant
) -> None:
    uid = await pending_contact(client, await new_tenant())
    first = (await client.post(f"/users/{uid}/invite")).json()

    again = await client.post(f"/users/{uid}/invite")

    assert again.status_code == 200
    assert again.json()["status"] == "invited"
    assert again.json()["updated_at"] == first["updated_at"], "a retry changes nothing"


async def test_an_active_user_is_not_waiting_for_an_invitation(
    client: httpx.AsyncClient, new_tenant: NewTenant
) -> None:
    created = (await client.post("/users", json=external(await new_tenant()))).json()

    response = await client.post(f"/users/{created['uid']}/invite")

    assert response.status_code == 409
    assert response.json()["code"] == "not_pending_approval"
    assert (await client.get(f"/users/{created['uid']}")).json()["status"] == "active"


async def test_a_disabled_user_stays_disabled(
    client: httpx.AsyncClient, new_tenant: NewTenant
) -> None:
    uid = await pending_contact(client, await new_tenant())
    assert (await client.delete(f"/users/{uid}")).status_code == 204

    response = await client.post(f"/users/{uid}/invite")

    assert response.status_code == 409
    assert (await client.get(f"/users/{uid}")).json()["status"] == "disabled"


async def test_an_internal_user_is_not_found(client: httpx.AsyncClient) -> None:
    staff = (await client.post("/users", json=internal("pending@mckesson.com"))).json()
    await client.patch(f"/users/{staff['uid']}", json={"status": "pending_approval"})

    response = await client.post(f"/users/{staff['uid']}/invite")

    assert response.status_code == 404
    assert (await client.get(f"/users/{staff['uid']}")).json()["status"] == "pending_approval"


async def test_an_unknown_uid_is_not_found(client: httpx.AsyncClient) -> None:
    response = await client.post("/users/00000000-0000-0000-0000-00000000dead/invite")
    assert response.status_code == 404
