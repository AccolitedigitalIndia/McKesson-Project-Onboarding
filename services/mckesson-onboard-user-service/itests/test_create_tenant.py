"""POST /tenant: the customer tenant of an onboarding, found or made by its Salesforce Account."""

from __future__ import annotations

import asyncio
import uuid
from collections.abc import AsyncIterator

import httpx
import pytest_asyncio
from mckesson_db import normalize_url
from mckesson_db.constants import SYSTEM_USER_UID
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine

from app.main import create_app
from testing.helpers import TEST_SERVICE_TOKEN, AsTheRouteCaller, make_settings


def body(code: str | None = None, account: str | None = None) -> dict[str, str]:
    suffix = uuid.uuid4().hex[:8].upper()
    return {
        "tenant_code": code or f"TC{suffix}",
        "name": "Patel Ophthalmology",
        "salesforce_account_id": account or f"001{suffix}",
    }


@pytest_asyncio.fixture
async def engine(database_url: str, system_user: None) -> AsyncIterator[AsyncEngine]:
    """The tenants and numbers these tests make are removed after each test."""
    eng = create_async_engine(normalize_url(database_url))
    yield eng
    async with eng.begin() as conn:
        await conn.execute(
            text(
                "DELETE FROM runtime.tenant_id WHERE tenant_uid IN "
                "(SELECT uid FROM onboard.tenant WHERE tenant_code LIKE 'TC%')"
            )
        )
        await conn.execute(text("DELETE FROM onboard.tenant WHERE tenant_code LIKE 'TC%'"))
    await eng.dispose()


async def numbers(engine: AsyncEngine, tenant_uid: str) -> list[tuple[str, str]]:
    async with engine.connect() as conn:
        rows = await conn.execute(
            text("SELECT id_type, id_value FROM runtime.tenant_id WHERE tenant_uid = :t"),
            {"t": tenant_uid},
        )
        return [(r[0], r[1]) for r in rows]


async def test_a_new_tenant_is_created_with_its_number(
    client: httpx.AsyncClient, engine: AsyncEngine
) -> None:
    payload = body()
    response = await client.post("/tenant", json=payload)
    assert response.status_code == 201
    out = response.json()
    assert out["created"] is True
    assert await numbers(engine, out["tenant_uid"]) == [
        ("salesforce_account", payload["salesforce_account_id"])
    ]


async def test_the_same_account_again_finds_the_tenant(
    client: httpx.AsyncClient, engine: AsyncEngine
) -> None:
    payload = body()
    first = (await client.post("/tenant", json=payload)).json()
    again = await client.post("/tenant", json=payload)
    assert again.status_code == 200
    assert again.json() == {"tenant_uid": first["tenant_uid"], "created": False}


async def test_a_returning_customer_gets_its_tenant_whatever_the_code(
    client: httpx.AsyncClient, engine: AsyncEngine
) -> None:
    payload = body()
    first = (await client.post("/tenant", json=payload)).json()
    again = await client.post("/tenant", json={**payload, "tenant_code": body()["tenant_code"]})
    assert again.status_code == 200
    assert again.json()["tenant_uid"] == first["tenant_uid"]


async def test_a_code_held_by_another_customer_is_refused(
    client: httpx.AsyncClient, engine: AsyncEngine
) -> None:
    first = body()
    await client.post("/tenant", json=first)
    other = body(code=first["tenant_code"])
    response = await client.post("/tenant", json=other)
    assert response.status_code == 409
    assert response.json()["code"] == "tenant_code_taken"


async def test_an_actor_that_is_no_user_is_422_actor_not_found_not_a_taken_code(
    client: httpx.AsyncClient, engine: AsyncEngine
) -> None:
    payload = body()
    response = await client.post(
        "/tenant", json=payload, headers={"x-actor-uid": str(uuid.uuid4())}
    )
    assert response.status_code == 422
    assert response.json()["code"] == "actor_not_found"
    # nothing was left behind, so the same call with a real (or no) actor creates it
    assert (await client.post("/tenant", json=payload)).status_code == 201


async def test_a_code_with_no_number_gets_the_number_attached(
    client: httpx.AsyncClient, engine: AsyncEngine
) -> None:
    payload = body()
    async with engine.begin() as conn:
        uid = (
            await conn.execute(
                text(
                    "INSERT INTO onboard.tenant (tenant_code, tenant_type, name, created_by, "
                    "updated_by) VALUES (:c, 'external', 'x', :s, :s) RETURNING uid"
                ),
                {"c": payload["tenant_code"], "s": SYSTEM_USER_UID},
            )
        ).scalar_one()
    response = await client.post("/tenant", json=payload)
    assert response.status_code == 200
    assert response.json() == {"tenant_uid": str(uid), "created": False}
    assert await numbers(engine, str(uid)) == [
        ("salesforce_account", payload["salesforce_account_id"])
    ]


async def test_a_code_naming_a_tenant_someone_else_made_is_not_adopted(
    client: httpx.AsyncClient, engine: AsyncEngine
) -> None:
    """An empty shell made by another caller (invitation-service, a person) may be about to get
    its first user: only a tenant this same caller made is adopted."""
    payload = body()
    maker = uuid.uuid4()
    async with engine.begin() as conn:
        await conn.execute(
            text(
                'INSERT INTO onboard."user" (uid, user_type, email, display_name, status, '
                "created_by, updated_by) VALUES (:u, 'internal', :e, 'Maker', 'active', :s, :s)"
            ),
            {"u": maker, "e": f"maker{maker.hex[:8]}@mckesson.com", "s": SYSTEM_USER_UID},
        )
        shell = (
            await conn.execute(
                text(
                    "INSERT INTO onboard.tenant (tenant_code, tenant_type, name, created_by, "
                    "updated_by) VALUES (:c, 'external', 'x', :m, :m) RETURNING uid"
                ),
                {"c": payload["tenant_code"], "m": maker},
            )
        ).scalar_one()
    response = await client.post("/tenant", json=payload)
    assert response.status_code == 409
    assert response.json()["code"] == "tenant_code_taken"
    assert await numbers(engine, str(shell)) == []


async def test_a_code_naming_a_tenant_that_already_has_a_user_is_not_adopted(
    client: httpx.AsyncClient, engine: AsyncEngine
) -> None:
    """The code on a start event is not proof the tenant is this customer's: a tenant made by an
    invitation or by hand (no number) that already has a user stays that customer's (409)."""
    payload = body()
    email = f"owner{uuid.uuid4().hex[:8]}@example.com"
    async with engine.begin() as conn:
        uid = (
            await conn.execute(
                text(
                    "INSERT INTO onboard.tenant (tenant_code, tenant_type, name) "
                    "VALUES (:c, 'external', 'x') RETURNING uid"
                ),
                {"c": payload["tenant_code"]},
            )
        ).scalar_one()
    try:
        joined = await client.put(
            f"/tenants/{uid}/primary-contact", json={"email": email, "first_name": "Ann"}
        )
        assert joined.status_code == 200, joined.text
        response = await client.post("/tenant", json=payload)
        assert response.status_code == 409
        assert response.json()["code"] == "tenant_code_taken"
        assert await numbers(engine, str(uid)) == [], "no number was attached to it"
    finally:
        async with engine.begin() as conn:
            await conn.execute(
                text("DELETE FROM onboard.user_tenant WHERE tenant_uid = :t"), {"t": uid}
            )
            await conn.execute(
                text("DELETE FROM onboard.user_addon_info WHERE okta_login = :e"), {"e": email}
            )
            await conn.execute(text('DELETE FROM onboard."user" WHERE email = :e'), {"e": email})


async def test_two_simultaneous_requests_make_one_tenant(
    database_url: str, engine: AsyncEngine
) -> None:
    payload = body()
    app = create_app(make_settings(database_url))
    async with app.router.lifespan_context(app):
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(
            transport=transport, base_url="http://test", auth=AsTheRouteCaller(app)
        ) as c:
            a, b = await asyncio.gather(
                c.post("/tenant", json=payload), c.post("/tenant", json=payload)
            )
    assert sorted([a.status_code, b.status_code]) == [200, 201]
    assert a.json()["tenant_uid"] == b.json()["tenant_uid"]


async def test_two_simultaneous_requests_for_one_account_make_one_tenant_whatever_the_codes(
    database_url: str, engine: AsyncEngine
) -> None:
    first = body()
    second = body(account=first["salesforce_account_id"])
    app = create_app(make_settings(database_url))
    async with app.router.lifespan_context(app):
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(
            transport=transport, base_url="http://test", auth=AsTheRouteCaller(app)
        ) as c:
            a, b = await asyncio.gather(
                c.post("/tenant", json=first), c.post("/tenant", json=second)
            )
    assert sorted([a.status_code, b.status_code]) == [200, 201]
    assert a.json()["tenant_uid"] == b.json()["tenant_uid"]
    async with engine.connect() as conn:
        left = (
            await conn.execute(
                text("SELECT count(*) FROM onboard.tenant WHERE tenant_code IN (:a, :b)"),
                {"a": first["tenant_code"], "b": second["tenant_code"]},
            )
        ).scalar_one()
    assert left == 1  # the loser's tenant row was rolled back with its number


async def test_missing_fields_are_422(client: httpx.AsyncClient) -> None:
    for missing in ("tenant_code", "name", "salesforce_account_id"):
        payload = body()
        del payload[missing]
        assert (await client.post("/tenant", json=payload)).status_code == 422
    assert (
        await client.post("/tenant", json={**body(), "tenant_code": "bad code"})
    ).status_code == 422


async def test_only_the_workflow_runner_may_call(
    client: httpx.AsyncClient,
) -> None:
    # the admin service's key opens other routes, not this one
    response = await client.post(
        "/tenant", json=body(), headers={"x-service-token": TEST_SERVICE_TOKEN}
    )
    assert response.status_code == 403


async def test_two_simultaneous_requests_for_one_code_and_different_accounts_give_one_409(
    database_url: str, engine: AsyncEngine
) -> None:
    first = body()
    second = body(code=first["tenant_code"])
    app = create_app(make_settings(database_url))
    async with app.router.lifespan_context(app):
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(
            transport=transport, base_url="http://test", auth=AsTheRouteCaller(app)
        ) as c:
            a, b = await asyncio.gather(
                c.post("/tenant", json=first), c.post("/tenant", json=second)
            )
    assert sorted([a.status_code, b.status_code]) == [201, 409]
    loser = a if a.status_code == 409 else b
    assert loser.json()["code"] == "tenant_code_taken"
    async with engine.connect() as conn:
        held = (
            await conn.execute(
                text(
                    "SELECT count(*) FROM runtime.tenant_id t "
                    "JOIN onboard.tenant o ON o.uid = t.tenant_uid WHERE o.tenant_code = :c"
                ),
                {"c": first["tenant_code"]},
            )
        ).scalar_one()
    assert held == 1  # one tenant never holds two Salesforce accounts


async def test_two_accounts_adopting_one_numberless_tenant_give_one_409(
    database_url: str, engine: AsyncEngine
) -> None:
    first = body()
    second = body(code=first["tenant_code"])
    async with engine.begin() as conn:  # a tenant an invitation made: a code and no number yet
        await conn.execute(
            text(
                "INSERT INTO onboard.tenant "
                "(tenant_code, tenant_type, name, created_by, updated_by) "
                "VALUES (:c, 'external', 'Invited', 'ffffffff-ffff-ffff-ffff-ffffffffffff', "
                "'ffffffff-ffff-ffff-ffff-ffffffffffff')"
            ),
            {"c": first["tenant_code"]},
        )
    app = create_app(make_settings(database_url))
    async with app.router.lifespan_context(app):
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(
            transport=transport, base_url="http://test", auth=AsTheRouteCaller(app)
        ) as c:
            a, b = await asyncio.gather(
                c.post("/tenant", json=first), c.post("/tenant", json=second)
            )
    assert sorted([a.status_code, b.status_code]) == [200, 409]
