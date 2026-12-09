"""A user belongs to several tenants: POST/DELETE /users/{uid}/tenants and the tenant filter."""

from __future__ import annotations

import uuid
from collections.abc import Awaitable, Callable

import httpx
from mckesson_db import (
    INTERNAL_TENANT_UID,
    PROVIDER_SOLUTIONS_TENANT_UID,
    SES_TENANT_UID,
    normalize_url,
)
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

from tests.integration.test_create_get import external, internal

NewTenant = Callable[..., Awaitable[str]]
INTERNAL = str(INTERNAL_TENANT_UID)
PS = str(PROVIDER_SOLUTIONS_TENANT_UID)  # where new staff are placed


def primary(tenant: str, email: str = "buyer@acme.com") -> dict[str, object]:
    """An external primary user (the contact who leads an onboarding)."""
    return {**external(tenant, email), "is_primary": True}


async def create(client: httpx.AsyncClient, body: dict[str, object]) -> dict[str, object]:
    return (await client.post("/users", json=body)).json()  # type: ignore[no-any-return]


async def test_add_tenant_gives_the_user_both_tenants(
    client: httpx.AsyncClient, new_tenant: NewTenant
) -> None:
    first, second = await new_tenant(), await new_tenant()
    user = await create(client, primary(first))
    response = await client.post(f"/users/{user['uid']}/tenants", json={"tenant_uid": second})
    assert response.status_code == 200
    assert response.json()["tenant_uids"] == [first, second]  # oldest membership first
    fetched = await client.get(f"/users/{user['uid']}")
    assert fetched.json()["tenant_uids"] == [first, second]


async def test_add_tenant_records_the_actor(
    client: httpx.AsyncClient, new_tenant: NewTenant, database_url: str
) -> None:
    from mckesson_db import normalize_url
    from sqlalchemy import text
    from sqlalchemy.ext.asyncio import create_async_engine

    actor = (await create(client, internal("actor@mckesson.com")))["uid"]
    user = await create(client, primary(await new_tenant()))
    second = await new_tenant()
    await client.post(
        f"/users/{user['uid']}/tenants",
        json={"tenant_uid": second},
        headers={"X-Actor-Uid": str(actor)},
    )
    engine = create_async_engine(normalize_url(database_url))
    async with engine.begin() as conn:
        row = await conn.execute(
            text(
                "SELECT created_by::text, updated_by::text FROM onboard.user_tenant "
                "WHERE user_uid = :u AND tenant_uid = :t"
            ),
            {"u": user["uid"], "t": second},
        )
        assert row.one() == (actor, actor)
    await engine.dispose()


async def test_adding_the_same_tenant_twice_is_409(
    client: httpx.AsyncClient, new_tenant: NewTenant
) -> None:
    tenant = await new_tenant()
    user = await create(client, primary(tenant))
    response = await client.post(f"/users/{user['uid']}/tenants", json={"tenant_uid": tenant})
    assert response.status_code == 409
    assert response.json()["code"] == "already_member"
    assert (await client.get(f"/users/{user['uid']}")).json()["tenant_uids"] == [tenant]


async def tenant_rows(database_url: str, code: str) -> list[tuple[str, str, str]]:
    """(type, name, status) of every tenant with this code."""
    engine = create_async_engine(normalize_url(database_url))
    async with engine.connect() as conn:
        rows = await conn.execute(
            text("SELECT tenant_type, name, status FROM onboard.tenant WHERE tenant_code = :c"),
            {"c": code},
        )
        found = [(r[0], r[1], r[2]) for r in rows]
    await engine.dispose()
    return found


async def drop_tenant(database_url: str, code: str) -> None:
    """Remove a tenant a test made through the API (the fixture only knows its own)."""
    engine = create_async_engine(normalize_url(database_url))
    async with engine.begin() as conn:
        await conn.execute(
            text(
                "DELETE FROM onboard.user_tenant WHERE tenant_uid IN "
                "(SELECT uid FROM onboard.tenant WHERE tenant_code = :c)"
            ),
            {"c": code},
        )
        await conn.execute(text("DELETE FROM onboard.tenant WHERE tenant_code = :c"), {"c": code})
    await engine.dispose()


def fresh_code() -> str:
    return "N" + uuid.uuid4().hex[:10].upper()


async def test_a_tenant_code_nobody_has_is_created_when_asked(
    client: httpx.AsyncClient, new_tenant: NewTenant, database_url: str
) -> None:
    first, code = await new_tenant(), fresh_code()
    user = await create(client, primary(first))
    try:
        response = await client.post(
            f"/users/{user['uid']}/tenants", json={"tenant_code": code, "create_tenant": True}
        )
        assert response.status_code == 200
        assert len(response.json()["tenant_uids"]) == 2
        assert await tenant_rows(database_url, code) == [("external", code, "active")]
    finally:
        await drop_tenant(database_url, code)


async def test_a_tenant_code_nobody_has_is_422_unless_creation_is_asked_for(
    client: httpx.AsyncClient, new_tenant: NewTenant, database_url: str
) -> None:
    user, code = await create(client, primary(await new_tenant())), fresh_code()

    response = await client.post(f"/users/{user['uid']}/tenants", json={"tenant_code": code})

    assert response.status_code == 422
    assert response.json()["code"] == "tenant_not_found"
    assert await tenant_rows(database_url, code) == []


async def test_a_tenant_code_that_exists_is_used_not_created_again(
    client: httpx.AsyncClient, new_tenant: NewTenant, database_url: str
) -> None:
    code = fresh_code()
    second = await new_tenant(code)
    user = await create(client, primary(await new_tenant()))

    response = await client.post(
        f"/users/{user['uid']}/tenants", json={"tenant_code": code, "create_tenant": True}
    )

    assert response.status_code == 200
    assert response.json()["tenant_uids"][-1] == second
    assert len(await tenant_rows(database_url, code)) == 1


async def test_asking_for_a_created_tenant_twice_is_409_and_makes_one_tenant(
    client: httpx.AsyncClient, new_tenant: NewTenant, database_url: str
) -> None:
    user, code = await create(client, primary(await new_tenant())), fresh_code()
    body = {"tenant_code": code, "create_tenant": True}
    try:
        assert (await client.post(f"/users/{user['uid']}/tenants", json=body)).status_code == 200
        again = await client.post(f"/users/{user['uid']}/tenants", json=body)
        assert again.status_code == 409
        assert again.json()["code"] == "already_member"
        assert len(await tenant_rows(database_url, code)) == 1
    finally:
        await drop_tenant(database_url, code)


async def test_no_tenant_is_created_for_a_user_that_does_not_exist(
    client: httpx.AsyncClient, database_url: str
) -> None:
    code = fresh_code()

    response = await client.post(
        f"/users/{uuid.uuid4()}/tenants", json={"tenant_code": code, "create_tenant": True}
    )

    assert response.status_code == 404
    assert await tenant_rows(database_url, code) == []


async def test_add_internal_tenant_to_an_external_user_is_422(
    client: httpx.AsyncClient, new_tenant: NewTenant
) -> None:
    """The type rule now lives in a trigger on user_tenant; it must still answer tenant_mismatch."""
    tenant = await new_tenant()
    user = await create(client, primary(tenant))
    response = await client.post(f"/users/{user['uid']}/tenants", json={"tenant_uid": INTERNAL})
    assert response.status_code == 422
    assert response.json()["code"] == "tenant_mismatch"
    assert (await client.get(f"/users/{user['uid']}")).json()["tenant_uids"] == [tenant]


async def test_add_external_tenant_to_an_internal_user_is_422(
    client: httpx.AsyncClient, new_tenant: NewTenant
) -> None:
    user = await create(client, internal())
    response = await client.post(
        f"/users/{user['uid']}/tenants", json={"tenant_uid": await new_tenant()}
    )
    assert response.status_code == 422
    assert response.json()["code"] == "tenant_mismatch"


async def test_add_unknown_tenant_is_422(client: httpx.AsyncClient, new_tenant: NewTenant) -> None:
    user = await create(client, primary(await new_tenant()))
    response = await client.post(
        f"/users/{user['uid']}/tenants", json={"tenant_uid": str(uuid.uuid4())}
    )
    assert response.status_code == 422
    assert response.json()["code"] == "tenant_mismatch"


async def test_add_tenant_unknown_user_is_404(
    client: httpx.AsyncClient, new_tenant: NewTenant
) -> None:
    response = await client.post(
        f"/users/{uuid.uuid4()}/tenants", json={"tenant_uid": await new_tenant()}
    )
    assert response.status_code == 404


async def test_session_usable_after_a_rejected_tenant(
    client: httpx.AsyncClient, new_tenant: NewTenant
) -> None:
    user = await create(client, primary(await new_tenant()))
    bad = await client.post(f"/users/{user['uid']}/tenants", json={"tenant_uid": INTERNAL})
    assert bad.status_code == 422
    good = await client.post(
        f"/users/{user['uid']}/tenants", json={"tenant_uid": await new_tenant()}
    )
    assert good.status_code == 200


async def test_remove_tenant(client: httpx.AsyncClient, new_tenant: NewTenant) -> None:
    first, second = await new_tenant(), await new_tenant()
    user = await create(client, primary(first))
    await client.post(f"/users/{user['uid']}/tenants", json={"tenant_uid": second})
    assert (await client.delete(f"/users/{user['uid']}/tenants/{first}")).status_code == 204
    assert (await client.get(f"/users/{user['uid']}")).json()["tenant_uids"] == [second]


async def test_the_last_tenant_cannot_be_removed(
    client: httpx.AsyncClient, new_tenant: NewTenant
) -> None:
    tenant = await new_tenant()
    user = await create(client, primary(tenant))
    response = await client.delete(f"/users/{user['uid']}/tenants/{tenant}")
    assert response.status_code == 409
    assert response.json()["code"] == "last_tenant"
    assert (await client.get(f"/users/{user['uid']}")).json()["tenant_uids"] == [tenant]


async def test_remove_unknown_membership_or_user_is_404(
    client: httpx.AsyncClient, new_tenant: NewTenant
) -> None:
    user = await create(client, primary(await new_tenant()))
    other = await new_tenant()
    assert (await client.delete(f"/users/{user['uid']}/tenants/{other}")).status_code == 404
    assert (await client.delete(f"/users/{uuid.uuid4()}/tenants/{other}")).status_code == 404


async def test_removed_tenant_can_be_added_again(
    client: httpx.AsyncClient, new_tenant: NewTenant
) -> None:
    first, second = await new_tenant(), await new_tenant()
    user = await create(client, primary(first))
    await client.post(f"/users/{user['uid']}/tenants", json={"tenant_uid": second})
    await client.delete(f"/users/{user['uid']}/tenants/{second}")
    again = await client.post(f"/users/{user['uid']}/tenants", json={"tenant_uid": second})
    assert again.status_code == 200
    assert set(again.json()["tenant_uids"]) == {first, second}


async def test_list_filter_finds_a_multi_tenant_user_under_each_tenant_once(
    client: httpx.AsyncClient, new_tenant: NewTenant
) -> None:
    first, second = await new_tenant(), await new_tenant()
    shared = await create(client, primary(first, "shared@acme.com"))
    await client.post(f"/users/{shared['uid']}/tenants", json={"tenant_uid": second})
    await create(client, primary(first, "only-first@acme.com"))

    under_first = (await client.get("/users", params={"tenant_uid": first})).json()
    under_second = (await client.get("/users", params={"tenant_uid": second})).json()
    assert under_first["total"] == 2
    assert len(under_first["items"]) == 2  # no duplicate row for the shared user
    assert [u["uid"] for u in under_second["items"]] == [shared["uid"]]
    assert under_second["total"] == 1
    assert set(under_second["items"][0]["tenant_uids"]) == {first, second}


async def test_removed_tenant_no_longer_lists_the_user(
    client: httpx.AsyncClient, new_tenant: NewTenant
) -> None:
    first, second = await new_tenant(), await new_tenant()
    user = await create(client, primary(first))
    await client.post(f"/users/{user['uid']}/tenants", json={"tenant_uid": second})
    await client.delete(f"/users/{user['uid']}/tenants/{first}")
    assert (await client.get("/users", params={"tenant_uid": first})).json()["total"] == 0
    assert (await client.get("/users", params={"tenant_uid": second})).json()["total"] == 1


async def test_a_non_primary_external_user_can_get_a_second_tenant(
    client: httpx.AsyncClient, new_tenant: NewTenant
) -> None:
    """The administrator may give any customer a second tenant (MPL971_0001 dropped the rule)."""
    first, second = await new_tenant(), await new_tenant()
    user = await create(client, external(first))
    response = await client.post(f"/users/{user['uid']}/tenants", json={"tenant_uid": second})
    assert response.status_code == 200
    assert (await client.get(f"/users/{user['uid']}")).json()["tenant_uids"] == [first, second]


async def test_an_internal_user_can_belong_to_several_internal_tenants(
    client: httpx.AsyncClient,
) -> None:
    user = await create(client, internal("two-groups@mckesson.com"))
    response = await client.post(
        f"/users/{user['uid']}/tenants", json={"tenant_uid": str(SES_TENANT_UID)}
    )
    assert response.status_code == 200
    assert set(response.json()["tenant_uids"]) == {PS, str(SES_TENANT_UID)}
