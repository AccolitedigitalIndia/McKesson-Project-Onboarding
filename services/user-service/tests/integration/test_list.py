from __future__ import annotations

from collections.abc import Awaitable, Callable

import httpx

from tests.integration.test_create_get import external, internal

NewTenant = Callable[..., Awaitable[str]]


async def make_users(client: httpx.AsyncClient, n: int) -> list[str]:
    uids = []
    for i in range(n):
        response = await client.post("/users", json=internal(f"user{i}@mckesson.com"))
        uids.append(response.json()["uid"])
    return uids


async def test_list_returns_total_and_page(client: httpx.AsyncClient) -> None:
    await make_users(client, 3)
    body = (await client.get("/users", params={"limit": 2})).json()
    assert body["total"] == 3
    assert (body["limit"], body["offset"]) == (2, 0)
    assert len(body["items"]) == 2


async def test_list_paging_is_stable_order(client: httpx.AsyncClient) -> None:
    uids = await make_users(client, 4)
    first = (await client.get("/users", params={"limit": 2, "offset": 0})).json()["items"]
    second = (await client.get("/users", params={"limit": 2, "offset": 2})).json()["items"]
    assert [u["uid"] for u in first + second] == uids


async def test_filter_by_tenant_type_status(
    client: httpx.AsyncClient, new_tenant: NewTenant
) -> None:
    tenant = await new_tenant()
    await client.post("/users", json=internal())
    await client.post("/users", json=external(tenant))
    await client.post("/users", json=external(tenant, "other@acme.com"))

    by_tenant = (await client.get("/users", params={"tenant_uid": tenant})).json()
    assert by_tenant["total"] == 2
    by_type = (await client.get("/users", params={"user_type": "internal"})).json()
    assert by_type["total"] == 1
    active = (await client.get("/users", params={"tenant_uid": tenant, "status": "active"})).json()
    assert active["total"] == 2
    disabled = (
        await client.get("/users", params={"tenant_uid": tenant, "status": "disabled"})
    ).json()
    assert disabled["total"] == 0


async def test_email_filter_is_case_insensitive(client: httpx.AsyncClient) -> None:
    await client.post("/users", json=internal("Mixed.Case@mckesson.com"))
    await client.post("/users", json=internal("other@mckesson.com"))
    body = (await client.get("/users", params={"email": "MIXED.case@MCKESSON.com"})).json()
    assert body["total"] == 1


async def test_list_empty_returns_empty_items(client: httpx.AsyncClient) -> None:
    body = (await client.get("/users")).json()
    assert body == {"items": [], "total": 0, "limit": 50, "offset": 0}
