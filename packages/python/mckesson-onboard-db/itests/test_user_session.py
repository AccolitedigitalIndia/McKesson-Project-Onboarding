"""onboard.user_session: one row per signed-in session, for a user of any type."""

from __future__ import annotations

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine
from testing.helpers import (
    INTERNAL_TENANT,
    alembic,
    column,
    must_fail,
    new_tenant,
    new_user,
    scalar,
    wipe_database,
)

_INSERT = (
    "INSERT INTO onboard.user_session (user_uid, token_hash, idp_issuer, expires_at) "
    "VALUES (:u, decode(:h, 'hex'), 'https://idp.example.test', now() + interval '8 hours')"
)


async def test_the_table_has_exactly_the_columns_the_design_calls_for(
    conn: AsyncConnection,
) -> None:
    """No groups snapshot, no tenant, no revocation columns: see the session design."""
    columns = await column(
        conn,
        "SELECT column_name FROM information_schema.columns "
        "WHERE table_schema = 'onboard' AND table_name = 'user_session'",
    )
    assert set(columns) == {
        "uid",
        "created_at",
        "updated_at",
        "created_by",
        "updated_by",
        "retention_days",
        "user_uid",
        "token_hash",
        "idp_issuer",
        "idp_session_id",
        "expires_at",
        "last_seen_at",
        "role_refreshed_at",
        "idp_refresh_token_enc",
        "view_role",
    }


async def test_a_session_can_belong_to_an_internal_or_an_external_user(
    conn: AsyncConnection,
) -> None:
    staff = await new_user(conn, "internal", INTERNAL_TENANT, "staff@example.com")
    customer = await new_user(conn, "external", await new_tenant(conn), "buyer@example.com")
    await conn.execute(text(_INSERT), {"u": staff, "h": "aa"})
    await conn.execute(text(_INSERT), {"u": customer, "h": "bb"})
    assert await scalar(conn, "SELECT count(*) FROM onboard.user_session") == 2


async def test_the_same_secret_hash_cannot_be_stored_twice(conn: AsyncConnection) -> None:
    uid = await new_user(conn, "internal", INTERNAL_TENANT)
    await conn.execute(text(_INSERT), {"u": uid, "h": "cc"})
    await must_fail(conn, _INSERT, "user_session_token_hash_uk", u=uid, h="cc")


async def test_a_session_must_expire_after_it_was_created(conn: AsyncConnection) -> None:
    uid = await new_user(conn, "internal", INTERNAL_TENANT)
    await must_fail(
        conn,
        "INSERT INTO onboard.user_session (user_uid, token_hash, idp_issuer, expires_at) "
        "VALUES (:u, decode('dd', 'hex'), 'https://idp', now() - interval '1 minute')",
        "user_session_expiry_ck",
        u=uid,
    )


async def test_the_issuer_is_required(conn: AsyncConnection) -> None:
    uid = await new_user(conn, "internal", INTERNAL_TENANT)
    await must_fail(
        conn,
        "INSERT INTO onboard.user_session (user_uid, token_hash, expires_at) "
        "VALUES (:u, decode('ee', 'hex'), now() + interval '1 hour')",
        "idp_issuer",
        u=uid,
    )


async def test_a_session_needs_an_existing_user(conn: AsyncConnection) -> None:
    await must_fail(
        conn,
        _INSERT,
        "user_session_user_uid_fk",
        u="00000000-0000-0000-0000-0000000000ff",
        h="ff",
    )


async def test_deleting_the_user_deletes_their_sessions(conn: AsyncConnection) -> None:
    uid = await new_user(conn, "internal", INTERNAL_TENANT)
    await conn.execute(text(_INSERT), {"u": uid, "h": "01"})
    await conn.execute(text('DELETE FROM onboard."user" WHERE uid = :u'), {"u": uid})
    assert await scalar(conn, "SELECT count(*) FROM onboard.user_session") == 0


async def test_downgrading_0009_removes_the_table_and_upgrading_brings_it_back(
    engine: AsyncEngine,
) -> None:
    await wipe_database()
    alembic("upgrade", "head")
    alembic("downgrade", "0008")
    async with engine.connect() as c:
        assert await scalar(c, "SELECT to_regclass('onboard.user_session') IS NULL") is True
        assert await scalar(c, "SELECT version_num FROM alembic_version") == "0008"
    alembic("upgrade", "head")
    async with engine.connect() as c:
        assert await scalar(c, "SELECT to_regclass('onboard.user_session') IS NOT NULL") is True
