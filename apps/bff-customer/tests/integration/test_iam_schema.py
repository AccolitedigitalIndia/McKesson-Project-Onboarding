# ruff: noqa: E501
"""The `iam` schema (migration 0003) against a real PostgreSQL 16 database.

Skipped unless TEST_DATABASE_URL is set. It WIPES that database (the public and
iam schemas) and rebuilds it with `alembic upgrade head`, so point it at a
throwaway database, never a real one:

    createdb iam_test
    TEST_DATABASE_URL=postgresql://user:pass@localhost:5432/iam_test pytest tests/integration/test_iam_schema.py

The "must fail" cases are the five listed in the schema document, plus the
other rules its constraints and triggers are meant to enforce. Each one names
the constraint or trigger that must reject it, so a statement that fails for
the wrong reason does not pass.
"""

from __future__ import annotations

import asyncio
import os
import subprocess
import sys
from collections.abc import AsyncIterator
from pathlib import Path

import pytest
import pytest_asyncio
from app.db.engine import normalize_url
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine, create_async_engine

pytestmark = pytest.mark.skipif(
    not os.getenv("TEST_DATABASE_URL"), reason="TEST_DATABASE_URL not set"
)

APP_ROOT = Path(__file__).resolve().parents[2]  # apps/bff-customer


def _alembic(*args: str) -> None:
    env = {**os.environ, "DATABASE_URL": os.environ["TEST_DATABASE_URL"]}
    result = subprocess.run(
        [sys.executable, "-m", "alembic", "-c", "alembic.ini", *args],
        cwd=APP_ROOT,
        env=env,
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stdout + result.stderr


async def _wipe() -> None:
    eng = create_async_engine(normalize_url(os.environ["TEST_DATABASE_URL"]))
    async with eng.begin() as c:
        await c.execute(text("DROP SCHEMA IF EXISTS iam CASCADE"))
        await c.execute(text("DROP SCHEMA public CASCADE"))
        await c.execute(text("CREATE SCHEMA public"))
    await eng.dispose()


@pytest.fixture(scope="module", autouse=True)
def _migrated_database() -> None:
    """Rebuild the database once for this file, with the real migrations."""
    asyncio.run(_wipe())
    _alembic("upgrade", "head")


@pytest_asyncio.fixture
async def engine() -> AsyncIterator[AsyncEngine]:
    eng = create_async_engine(normalize_url(os.environ["TEST_DATABASE_URL"]))
    yield eng
    await eng.dispose()


@pytest_asyncio.fixture
async def conn(engine: AsyncEngine) -> AsyncIterator[AsyncConnection]:
    """One connection per test, inside a transaction that is rolled back."""
    async with engine.connect() as c:
        trans = await c.begin()
        yield c
        await trans.rollback()


async def must_fail(conn: AsyncConnection, sql: str, reason: str, **params: object) -> None:
    """Run `sql` and require it to be rejected, with `reason` in the database's message."""
    sp = await conn.begin_nested()
    try:
        with pytest.raises(DBAPIError) as exc:
            await conn.execute(text(sql), params)
        assert reason in str(exc.value), f"rejected, but not by {reason}: {exc.value}"
    finally:
        await sp.rollback()


async def scalar(conn: AsyncConnection, sql: str, **params: object) -> object:
    return (await conn.execute(text(sql), params)).scalar_one()


async def new_tenant(conn: AsyncConnection, code: str = "ACME") -> int:
    return int(
        await scalar(
            conn,
            "INSERT INTO iam.tenant (tenant_code, tenant_type, name) "
            "VALUES (:c, 'external', 'Customer') RETURNING tenant_id",
            c=code,
        )  # type: ignore[arg-type]
    )


async def new_user(
    conn: AsyncConnection,
    user_type: str,
    tenant_id: int,
    email: str = "a@example.com",
    **extra: str,
) -> str:
    cols = ["user_type", "tenant_id", "email", "display_name", *extra]
    vals = [":user_type", ":tenant_id", ":email", "'Test'", *[f":{k}" for k in extra]]
    sql = f'INSERT INTO iam."user" ({", ".join(cols)}) VALUES ({", ".join(vals)}) RETURNING user_id'
    return str(
        await scalar(conn, sql, user_type=user_type, tenant_id=tenant_id, email=email, **extra)
    )


# --- the seed and the tenant rules ---------------------------------------------------------


async def test_seven_tables_and_tenant_one_are_created(conn: AsyncConnection) -> None:
    rows = await conn.execute(
        text(
            "SELECT table_name FROM information_schema.tables WHERE table_schema = 'iam' ORDER BY 1"
        )
    )
    assert [r[0] for r in rows] == [
        "auth_group",
        "auth_group_permission",
        "auth_permission",
        "tenant",
        "user",
        "user_addon_info",
        "user_permission",
    ]
    row = (
        await conn.execute(
            text("SELECT tenant_id, tenant_code, tenant_type, name, status FROM iam.tenant")
        )
    ).all()
    assert [tuple(r) for r in row] == [(1, "MCKESSON", "internal", "McKesson", "active")]


async def test_customer_tenants_are_numbered_from_1000(conn: AsyncConnection) -> None:
    assert await new_tenant(conn) == 1000
    assert await new_tenant(conn, "BETA") == 1001


async def test_second_internal_tenant_is_rejected(conn: AsyncConnection) -> None:  # doc case 1
    await must_fail(
        conn,
        "INSERT INTO iam.tenant (tenant_code, tenant_type, name) VALUES ('OTHER','internal','Other')",
        "tenant_reserved_id_ck",
    )


async def test_external_user_in_mckesson_tenant_is_rejected(
    conn: AsyncConnection,
) -> None:  # case 2
    await must_fail(
        conn,
        'INSERT INTO iam."user" (user_type, tenant_id, email, display_name) '
        "VALUES ('external', 1, 'a@example.com', 'A')",
        "user_tenant_fk",
    )


async def test_disabling_mckesson_is_rejected(conn: AsyncConnection) -> None:  # case 3
    await must_fail(
        conn,
        "UPDATE iam.tenant SET status = 'disabled' WHERE tenant_id = 1",
        "tenant_internal_active_ck",
    )


async def test_deleting_mckesson_is_rejected(conn: AsyncConnection) -> None:  # case 4
    await must_fail(
        conn, "DELETE FROM iam.tenant WHERE tenant_id = 1", "cannot be deleted or renumbered"
    )


async def test_renumbering_mckesson_is_rejected(conn: AsyncConnection) -> None:
    await must_fail(
        conn,
        "UPDATE iam.tenant SET tenant_id = 5 WHERE tenant_id = 1",
        "cannot be deleted or renumbered",
    )


async def test_internal_user_in_customer_tenant_is_rejected(
    conn: AsyncConnection,
) -> None:  # case 5
    tid = await new_tenant(conn)
    await must_fail(
        conn,
        'INSERT INTO iam."user" (user_type, tenant_id, email, display_name) '
        "VALUES ('internal', :t, 'b@example.com', 'B')",
        "user_tenant_fk",
        t=tid,
    )


@pytest.mark.parametrize("code", ["acme", "1ACME", "A", "HAS-DASH", "X" * 26])
async def test_bad_tenant_code_is_rejected(conn: AsyncConnection, code: str) -> None:
    await must_fail(
        conn,
        "INSERT INTO iam.tenant (tenant_code, tenant_type, name) VALUES (:c, 'external', 'X')",
        "tenant_code_format_ck" if len(code) <= 25 else "value too long",
        c=code,
    )


async def test_duplicate_tenant_code_is_rejected(conn: AsyncConnection) -> None:
    await new_tenant(conn, "ACME")
    await must_fail(
        conn,
        "INSERT INTO iam.tenant (tenant_code, tenant_type, name) VALUES ('ACME','external','Dup')",
        "tenant_code_uk",
    )


# --- users ------------------------------------------------------------------------------------


async def test_internal_user_in_tenant_one_and_external_in_customer_tenant(
    conn: AsyncConnection,
) -> None:
    internal = await new_user(conn, "internal", 1)
    tid = await new_tenant(conn)
    external = await new_user(conn, "external", tid, "c@example.com")
    assert internal != external


async def test_same_okta_user_cannot_exist_twice(conn: AsyncConnection) -> None:
    ids = {"idp_issuer": "https://okta.example/oauth2/x", "idp_user_id": "00u1"}
    await new_user(conn, "internal", 1, "a@example.com", **ids)
    await must_fail(
        conn,
        'INSERT INTO iam."user" (user_type, tenant_id, email, display_name, idp_issuer, idp_user_id) '
        "VALUES ('internal', 1, 'z@example.com', 'Z', :i, :u)",
        "user_idp_uk",
        i=ids["idp_issuer"],
        u=ids["idp_user_id"],
    )


async def test_unbound_users_may_share_null_idp_ids(conn: AsyncConnection) -> None:
    await new_user(conn, "internal", 1, "a@example.com")
    await new_user(conn, "internal", 1, "b@example.com")


async def test_issuer_without_user_id_is_rejected(conn: AsyncConnection) -> None:
    await must_fail(
        conn,
        'INSERT INTO iam."user" (user_type, tenant_id, email, display_name, idp_issuer) '
        "VALUES ('internal', 1, 'a@example.com', 'A', 'https://okta.example')",
        "user_idp_pair_ck",
    )


async def test_updated_at_moves_on_update(engine: AsyncEngine) -> None:
    # now() is frozen inside a transaction, so this needs two committed ones.
    async with engine.begin() as c:
        uid = await new_user(c, "internal", 1, "clock@example.com")
    try:
        async with engine.begin() as c:
            await c.execute(
                text("UPDATE iam.\"user\" SET display_name = 'New' WHERE user_id = :u"), {"u": uid}
            )
        async with engine.connect() as c:
            moved = await scalar(
                c, 'SELECT updated_at > created_at FROM iam."user" WHERE user_id = :u', u=uid
            )
        assert moved is True
    finally:
        async with engine.begin() as c:
            await c.execute(text('DELETE FROM iam."user" WHERE user_id = :u'), {"u": uid})


# --- user_addon_info ------------------------------------------------------------------------


async def test_external_user_can_have_okta_details_once(conn: AsyncConnection) -> None:
    tid = await new_tenant(conn)
    uid = await new_user(conn, "external", tid)
    await conn.execute(
        text("INSERT INTO iam.user_addon_info (user_id, okta_login) VALUES (:u, 'a@example.com')"),
        {"u": uid},
    )
    await must_fail(
        conn,
        "INSERT INTO iam.user_addon_info (user_id, okta_login) VALUES (:u, 'again@example.com')",
        "user_addon_info_pk",
        u=uid,
    )


async def test_internal_user_cannot_have_okta_details(conn: AsyncConnection) -> None:
    uid = await new_user(conn, "internal", 1)
    await must_fail(
        conn,
        "INSERT INTO iam.user_addon_info (user_id, okta_login) VALUES (:u, 'a@example.com')",
        "user_addon_info_user_fk",
        u=uid,
    )


async def test_bad_sync_state_is_rejected(conn: AsyncConnection) -> None:
    tid = await new_tenant(conn)
    uid = await new_user(conn, "external", tid)
    await must_fail(
        conn,
        "INSERT INTO iam.user_addon_info (user_id, okta_login, sync_state) VALUES (:u, 'a', 'weird')",
        "user_addon_info_sync_ck",
        u=uid,
    )


async def test_deleting_a_user_removes_okta_details_and_direct_grants(
    conn: AsyncConnection,
) -> None:
    tid = await new_tenant(conn)
    ext = await new_user(conn, "external", tid)
    await conn.execute(
        text("INSERT INTO iam.user_addon_info (user_id, okta_login) VALUES (:u, 'a')"), {"u": ext}
    )
    internal = await new_user(conn, "internal", 1, "i@example.com")
    pid = await scalar(
        conn,
        "INSERT INTO iam.auth_permission (code) VALUES ('case.view_all') RETURNING permission_id",
    )
    await conn.execute(
        text("INSERT INTO iam.user_permission (user_id, permission_id) VALUES (:u, :p)"),
        {"u": internal, "p": pid},
    )
    await conn.execute(
        text('DELETE FROM iam."user" WHERE user_id IN (:a, :b)'), {"a": ext, "b": internal}
    )
    assert await scalar(conn, "SELECT count(*) FROM iam.user_addon_info") == 0
    assert await scalar(conn, "SELECT count(*) FROM iam.user_permission") == 0


# --- groups and permissions -------------------------------------------------------------------


async def test_group_permission_mapping_and_cascade_rules(conn: AsyncConnection) -> None:
    gid = await scalar(
        conn,
        "INSERT INTO iam.auth_group (group_name) VALUES ('onboarding:admin') RETURNING group_id",
    )
    pid = await scalar(
        conn,
        "INSERT INTO iam.auth_permission (code) VALUES ('case.view_all') RETURNING permission_id",
    )
    await conn.execute(
        text("INSERT INTO iam.auth_group_permission (group_id, permission_id) VALUES (:g, :p)"),
        {"g": gid, "p": pid},
    )
    await must_fail(
        conn,
        "INSERT INTO iam.auth_group_permission (group_id, permission_id) VALUES (:g, :p)",
        "auth_group_permission_pk",
        g=gid,
        p=pid,
    )
    # a mapped permission cannot be deleted: deactivate it instead
    await must_fail(
        conn,
        "DELETE FROM iam.auth_permission WHERE permission_id = :p",
        "auth_group_permission_permission_fk",
        p=pid,
    )
    # deleting the group takes its mappings with it
    await conn.execute(text("DELETE FROM iam.auth_group WHERE group_id = :g"), {"g": gid})
    assert await scalar(conn, "SELECT count(*) FROM iam.auth_group_permission") == 0


async def test_group_name_and_permission_code_are_unique_and_case_sensitive(
    conn: AsyncConnection,
) -> None:
    await conn.execute(text("INSERT INTO iam.auth_group (group_name) VALUES ('Admins')"))
    await conn.execute(
        text("INSERT INTO iam.auth_group (group_name) VALUES ('admins')")
    )  # different
    await must_fail(
        conn, "INSERT INTO iam.auth_group (group_name) VALUES ('Admins')", "auth_group_name_uk"
    )
    await conn.execute(text("INSERT INTO iam.auth_permission (code) VALUES ('a.b')"))
    await must_fail(
        conn, "INSERT INTO iam.auth_permission (code) VALUES ('a.b')", "auth_permission_code_uk"
    )


async def test_external_user_cannot_get_direct_permissions(conn: AsyncConnection) -> None:
    tid = await new_tenant(conn)
    uid = await new_user(conn, "external", tid)
    pid = await scalar(
        conn,
        "INSERT INTO iam.auth_permission (code) VALUES ('case.view_all') RETURNING permission_id",
    )
    await must_fail(
        conn,
        "INSERT INTO iam.user_permission (user_id, permission_id) VALUES (:u, :p)",
        "user_permission_user_fk",
        u=uid,
        p=pid,
    )


async def test_group_ids_are_system_generated(conn: AsyncConnection) -> None:
    await must_fail(
        conn,
        "INSERT INTO iam.auth_group (group_id, group_name) VALUES (99, 'x')",
        "cannot insert a non-DEFAULT value",
    )


# --- migration round trip ---------------------------------------------------------------------


async def test_downgrade_removes_the_schema_and_upgrade_restores_it(engine: AsyncEngine) -> None:
    _alembic("downgrade", "0002")
    async with engine.connect() as c:
        left = await scalar(c, "SELECT count(*) FROM pg_namespace WHERE nspname = 'iam'")
        assert left == 0
    _alembic("upgrade", "head")
    async with engine.connect() as c:
        assert await scalar(c, "SELECT count(*) FROM iam.tenant WHERE tenant_id = 1") == 1
