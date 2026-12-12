# ruff: noqa: E501
"""The standard columns every table carries: uid, created_at, updated_at, created_by, updated_by, retention_days."""

from __future__ import annotations

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine
from testing.helpers import (
    INTERNAL_TENANT,
    TABLES,
    column,
    must_fail,
    new_tenant,
    new_user,
    regclass,
    scalar,
)


@pytest.mark.parametrize("table", TABLES)
async def test_every_table_has_the_standard_columns(conn: AsyncConnection, table: str) -> None:
    rows = await conn.execute(
        text(
            "SELECT column_name, data_type, is_nullable, column_default "
            "FROM information_schema.columns WHERE table_schema = 'onboard' AND table_name = :t "
            "AND column_name IN ('uid','created_at','updated_at','created_by','updated_by','retention_days')"
        ),
        {"t": table},
    )
    cols = {r[0]: (r[1], r[2], r[3]) for r in rows}
    assert cols["uid"] == ("uuid", "NO", "gen_random_uuid()")
    assert cols["created_at"] == ("timestamp with time zone", "NO", "now()")
    assert cols["updated_at"] == ("timestamp with time zone", "NO", "now()")
    assert cols["created_by"] == ("uuid", "YES", None)
    assert cols["updated_by"] == ("uuid", "YES", None)
    assert cols["retention_days"] == ("integer", "YES", None)


@pytest.mark.parametrize("table", TABLES)
async def test_uid_is_the_primary_key(conn: AsyncConnection, table: str) -> None:
    pk = await column(
        conn,
        "SELECT a.attname FROM pg_index i JOIN pg_attribute a "
        "ON a.attrelid = i.indrelid AND a.attnum = ANY (i.indkey) "
        f"WHERE i.indrelid = {regclass(table)} AND i.indisprimary",
    )
    assert pk == ["uid"]


@pytest.mark.parametrize("table", TABLES)
async def test_created_by_and_updated_by_point_at_user_uid(
    conn: AsyncConnection, table: str
) -> None:
    fks = await column(
        conn,
        "SELECT a.attname FROM pg_constraint c JOIN pg_attribute a "
        "ON a.attrelid = c.conrelid AND a.attnum = ANY (c.conkey) "
        f"WHERE c.contype = 'f' AND c.conrelid = {regclass(table)} "
        "AND c.confrelid = 'onboard.\"user\"'::regclass AND array_length(c.conkey, 1) = 1",
    )
    assert {"created_by", "updated_by"} <= set(fks)


@pytest.mark.parametrize("table", TABLES)
async def test_every_table_keeps_updated_at_current_with_a_trigger(
    conn: AsyncConnection, table: str
) -> None:
    triggers = await column(
        conn,
        f"SELECT tgname FROM pg_trigger WHERE tgrelid = {regclass(table)} AND NOT tgisinternal",
    )
    assert f"{table}_set_updated_at" in triggers


@pytest.mark.parametrize("table", TABLES)
async def test_every_table_checks_retention_days(conn: AsyncConnection, table: str) -> None:
    assert (
        await scalar(
            conn,
            "SELECT count(*) FROM pg_constraint "
            f"WHERE conrelid = {regclass(table)} AND contype = 'c' AND conname = :n",
            n=f"{table}_retention_days_ck",
        )
        == 1
    )


async def test_retention_days_must_be_positive_when_set(conn: AsyncConnection) -> None:
    for bad in (0, -1):
        await must_fail(
            conn,
            "INSERT INTO onboard.tenant (tenant_code, tenant_type, name, retention_days) "
            "VALUES ('RET', 'external', 'R', :d)",
            "tenant_retention_days_ck",
            d=bad,
        )
    await conn.execute(
        text(
            "INSERT INTO onboard.tenant (tenant_code, tenant_type, name, retention_days) VALUES ('KEEP30','external','K',30)"
        )
    )
    await conn.execute(
        text(
            "INSERT INTO onboard.tenant (tenant_code, tenant_type, name) VALUES ('NOLIMIT','external','N')"
        )
    )  # NULL = no limit


async def test_created_by_must_be_a_real_user(conn: AsyncConnection) -> None:
    tid = await new_tenant(conn)
    await must_fail(
        conn,
        'INSERT INTO onboard."user" (user_type, email, display_name, created_by) '
        "VALUES ('external', 'x@example.com', 'X', gen_random_uuid())",
        "user_created_by_fk",
    )
    author = await new_user(conn, "internal", INTERNAL_TENANT, "author@example.com")
    uid = await new_user(
        conn, "external", tid, "ok@example.com", created_by=author, updated_by=author
    )
    assert (
        await scalar(conn, 'SELECT created_by::text FROM onboard."user" WHERE uid = :u', u=uid)
        == author
    )


async def test_tenant_and_user_can_reference_each_other(conn: AsyncConnection) -> None:
    """The seed tenant has no creator; a later tenant can be created by a user of the first."""
    author = await new_user(conn, "internal", INTERNAL_TENANT, "author@example.com")
    tid = str(
        await scalar(
            conn,
            "INSERT INTO onboard.tenant (tenant_code, tenant_type, name, created_by, updated_by) "
            "VALUES ('MADE', 'external', 'Made', :a, :a) RETURNING uid",
            a=author,
        )
    )
    assert tid


async def test_updated_at_moves_on_update(engine: AsyncEngine) -> None:
    # now() is frozen inside a transaction, so this needs two committed ones.
    async with engine.begin() as c:
        uid = await new_user(c, "internal", INTERNAL_TENANT, "clock@example.com")
    try:
        async with engine.begin() as c:
            await c.execute(
                text("UPDATE onboard.\"user\" SET display_name = 'New' WHERE uid = :u"), {"u": uid}
            )
        async with engine.connect() as c:
            moved = await scalar(
                c, 'SELECT updated_at > created_at FROM onboard."user" WHERE uid = :u', u=uid
            )
        assert moved is True
    finally:
        async with engine.begin() as c:
            await c.execute(text('DELETE FROM onboard."user" WHERE uid = :u'), {"u": uid})


async def test_a_user_who_created_rows_cannot_be_deleted(conn: AsyncConnection) -> None:
    author = await new_user(conn, "internal", INTERNAL_TENANT, "author@example.com")
    await conn.execute(
        text(
            "INSERT INTO onboard.auth_group (group_name, role_type, created_by) VALUES ('g', 'internal', :a)"
        ),
        {"a": author},
    )
    await must_fail(
        conn, 'DELETE FROM onboard."user" WHERE uid = :a', "auth_group_created_by_fk", a=author
    )
