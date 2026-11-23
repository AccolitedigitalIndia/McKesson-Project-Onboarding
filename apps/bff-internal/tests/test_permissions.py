"""POST /permissions/sync against a real database (see conftest.py)."""

from __future__ import annotations

import asyncio

import pytest
from httpx import AsyncClient, Response
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

EMAIL = "specialist@mckesson.com"
INTERNAL_TENANT = "00000000-0000-0000-0000-000000000001"


async def _sync(client: AsyncClient, groups: list[str], email: str = EMAIL) -> Response:
    return await client.post("/permissions/sync", json={"email": email, "groups": groups})


async def _stored(engine: AsyncEngine, email: str = EMAIL) -> set[str]:
    async with engine.connect() as c:
        rows = await c.execute(
            text(
                "SELECT p.code FROM onboard.user_permission up "
                'JOIN onboard."user" u ON u.uid = up.user_uid '
                "JOIN onboard.auth_permission p ON p.uid = up.permission_uid "
                "WHERE lower(u.email) = lower(:e)"
            ),
            {"e": email},
        )
        return {r[0] for r in rows}


async def test_no_matching_group_is_403(client: AsyncClient, engine: AsyncEngine) -> None:
    r = await _sync(client, ["Nope"])
    assert r.status_code == 403
    assert await _stored(engine) == set()


async def test_group_without_actions_is_403(client: AsyncClient) -> None:
    assert (await _sync(client, ["NoActions"])).status_code == 403


async def test_inactive_group_is_ignored(client: AsyncClient) -> None:
    assert (await _sync(client, ["Retired"])).status_code == 403


async def test_inactive_permission_is_ignored(client: AsyncClient, engine: AsyncEngine) -> None:
    r = await _sync(client, ["Specialist"])
    assert r.status_code == 200
    assert r.json()["actions"] == ["case.update", "case.view"]  # no case.legacy
    assert await _stored(engine) == {"case.update", "case.view"}


async def test_unique_actions_across_groups(client: AsyncClient, engine: AsyncEngine) -> None:
    r = await _sync(client, ["TeamLead", "Admin"])
    assert r.status_code == 200
    expected = ["case.assign", "case.update", "case.view", "user.manage"]
    assert r.json()["actions"] == expected
    assert await _stored(engine) == set(expected)


async def test_second_call_replaces_previous_actions(
    client: AsyncClient, engine: AsyncEngine
) -> None:
    await _sync(client, ["Admin"])
    r = await _sync(client, ["Specialist"], email=EMAIL.upper())  # same user, different case
    assert r.status_code == 200
    assert await _stored(engine) == {"case.update", "case.view"}
    async with engine.connect() as c:
        users = (await c.execute(text('SELECT count(*) FROM onboard."user"'))).scalar_one()
    assert users == 1


async def test_failed_call_keeps_existing_actions(client: AsyncClient, engine: AsyncEngine) -> None:
    await _sync(client, ["Admin"])
    assert (await _sync(client, ["Nope"])).status_code == 403
    assert len(await _stored(engine)) == 4


async def test_new_user_is_internal_and_in_the_internal_tenant(
    client: AsyncClient, engine: AsyncEngine
) -> None:
    await _sync(client, ["TeamLead"])
    async with engine.connect() as c:
        row = (
            await c.execute(
                text(
                    "SELECT u.user_type, u.created_by, "
                    "array_agg(ut.tenant_uid::text) AS tenants "
                    'FROM onboard."user" u JOIN onboard.user_tenant ut ON ut.user_uid = u.uid '
                    "WHERE u.email = :e GROUP BY u.uid"
                ),
                {"e": EMAIL},
            )
        ).one()
    assert row.user_type == "internal"
    assert row.tenants == [INTERNAL_TENANT]
    assert row.created_by is None


async def test_external_user_is_rejected(client: AsyncClient, engine: AsyncEngine) -> None:
    async with engine.begin() as c:
        tenant = (
            await c.execute(
                text(
                    "INSERT INTO onboard.tenant (tenant_code, tenant_type, name) "
                    "VALUES ('ACME', 'external', 'Acme') RETURNING uid"
                )
            )
        ).scalar_one()
        user = (
            await c.execute(
                text(
                    'INSERT INTO onboard."user" (user_type, email, display_name) '
                    "VALUES ('external', 'ext@acme.com', 'Ext') RETURNING uid"
                )
            )
        ).scalar_one()
        await c.execute(
            text("INSERT INTO onboard.user_tenant (user_uid, tenant_uid) VALUES (:u, :t)"),
            {"u": user, "t": tenant},
        )
    assert (await _sync(client, ["Admin"], email="ext@acme.com")).status_code == 403


async def test_invalid_input_is_422(client: AsyncClient) -> None:
    assert (await _sync(client, [])).status_code == 422
    assert (await _sync(client, ["  "])).status_code == 422
    assert (await _sync(client, ["Admin"], email="not-an-email")).status_code == 422


async def test_two_internal_users_with_the_same_email_is_409(
    client: AsyncClient, engine: AsyncEngine
) -> None:
    async with engine.begin() as c:
        for name in ("one", "two"):
            user = (
                await c.execute(
                    text(
                        'INSERT INTO onboard."user" (user_type, email, display_name) '
                        "VALUES ('internal', :e, :n) RETURNING uid"
                    ),
                    {"e": "dup@mckesson.com", "n": name},
                )
            ).scalar_one()
            await c.execute(
                text("INSERT INTO onboard.user_tenant (user_uid, tenant_uid) VALUES (:u, :t)"),
                {"u": user, "t": INTERNAL_TENANT},
            )
    assert (await _sync(client, ["Admin"], email="dup@mckesson.com")).status_code == 409
    assert await _stored(engine, "dup@mckesson.com") == set()


async def test_simultaneous_first_calls_create_one_user(
    client: AsyncClient, engine: AsyncEngine
) -> None:
    email = "race@mckesson.com"
    responses = await asyncio.gather(*(_sync(client, ["TeamLead"], email=email) for _ in range(8)))
    assert [r.status_code for r in responses] == [200] * 8
    async with engine.connect() as c:
        users = (
            await c.execute(
                text('SELECT count(*) FROM onboard."user" WHERE email = :e'), {"e": email}
            )
        ).scalar_one()
    assert users == 1
    assert await _stored(engine, email) == {"case.view", "case.update", "case.assign"}


async def test_production_engine_path(real_client: AsyncClient, engine: AsyncEngine) -> None:
    """No session override: the app builds its own engine from DATABASE_URL."""
    r = await _sync(real_client, ["Admin"], email="prod@mckesson.com")
    assert r.status_code == 200
    assert len(await _stored(engine, "prod@mckesson.com")) == 4


async def test_503_when_database_url_is_not_set(
    client: AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.main import app
    from app.routes.permissions import get_session

    app.dependency_overrides.pop(get_session)  # use the real dependency
    monkeypatch.delenv("DATABASE_URL", raising=False)
    assert (await _sync(client, ["Admin"])).status_code == 503
