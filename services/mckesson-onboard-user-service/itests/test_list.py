from __future__ import annotations

from collections.abc import Awaitable, Callable

import httpx

from itests.test_create_get import external, internal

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


async def test_q_finds_part_of_a_name_or_an_address_in_any_case(client: httpx.AsyncClient) -> None:
    for email, name in (
        ("ann.lee@mckesson.com", "Ann Lee"),
        ("bob@mckesson.com", "Robert Brown"),
        ("100%_sure@mckesson.com", "Cee"),
    ):
        await client.post(
            "/users", json={"user_type": "internal", "email": email, "display_name": name}
        )

    async def found(q: str) -> list[str]:
        body = (await client.get("/users", params={"q": q})).json()
        return sorted(u["email"] for u in body["items"])

    assert await found("LEE") == ["ann.lee@mckesson.com"]  # the address, any case
    assert await found("robert") == ["bob@mckesson.com"]  # the name
    assert await found("@mckesson") == [
        "100%_sure@mckesson.com",
        "ann.lee@mckesson.com",
        "bob@mckesson.com",
    ]
    assert await found("%_") == ["100%_sure@mckesson.com"]  # wildcards in the term are literal
    assert await found("nobody") == []
    assert (await client.get("/users", params={"q": "  "})).json()[
        "total"
    ] == 3  # blank = no filter
    body = (await client.get("/users", params={"q": "mckesson", "limit": 2})).json()
    assert body["total"] == 3 and len(body["items"]) == 2  # the total counts every match


async def test_q_treats_a_backslash_literally_and_refuses_a_text_over_100_characters(
    client: httpx.AsyncClient,
) -> None:
    for email, name in (("back@mckesson.com", "Back\\Slash"), ("plain@mckesson.com", "Plain")):
        await client.post(
            "/users", json={"user_type": "internal", "email": email, "display_name": name}
        )

    body = (await client.get("/users", params={"q": "\\"})).json()
    assert [u["email"] for u in body["items"]] == ["back@mckesson.com"]

    assert (await client.get("/users", params={"q": "a" * 100})).status_code == 200
    assert (await client.get("/users", params={"q": "a" * 101})).status_code == 422


async def test_the_staff_app_is_shown_staff_only_whatever_it_asks_for(
    client: httpx.AsyncClient, new_tenant: Callable[..., Awaitable[str]]
) -> None:
    from app.callers import INVITATION_SERVICE
    from testing.helpers import (
        SERVICE_HEADERS,
        TEST_SERVICE_TOKENS,
    )  # SERVICE_HEADERS: bff-internal

    tenant = await new_tenant()
    made = [
        await client.post(
            "/users",
            json={"user_type": "internal", "email": "staff@mckesson.com", "display_name": "X"},
        ),
        await client.post(
            "/users",
            json={
                "user_type": "external",
                "tenant_uid": tenant,
                "email": "contact@clinic.com",
                "display_name": "Y",
            },
        ),
    ]
    assert [r.status_code for r in made] == [201, 201]

    for params in ({}, {"user_type": "external"}, {"user_type": "internal"}):
        body = (await client.get("/users", params=params, headers=SERVICE_HEADERS)).json()
        assert [u["email"] for u in body["items"]] == ["staff@mckesson.com"], params
        assert body["total"] == 1

    # The invitation service still sees both kinds (it looks addresses up).
    invitation = {"x-service-token": TEST_SERVICE_TOKENS[INVITATION_SERVICE]}
    both = (await client.get("/users", headers=invitation)).json()
    assert both["total"] == 2
