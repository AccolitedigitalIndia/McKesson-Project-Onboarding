# ruff: noqa: E501
"""SOFTDEL_0001: roles, permissions, mappings and assignments are deactivated, never deleted.

The database keeps ``deactivated_at`` in step with ``is_active`` (trigger) and refuses a row where
the two disagree (check constraint), whoever writes it.
"""

from __future__ import annotations

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection
from testing.helpers import INTERNAL_TENANT, must_fail, new_permission, new_user, scalar


async def _group(conn: AsyncConnection) -> str:
    return str(
        await scalar(
            conn,
            "INSERT INTO onboard.auth_group (group_name, role_type) VALUES ('softdel:role', 'internal') RETURNING uid",
        )
    )


async def _deactivated_at(conn: AsyncConnection, table: str, uid: str) -> object:
    return await scalar(conn, f"SELECT deactivated_at FROM onboard.{table} WHERE uid = :u", u=uid)


async def test_an_active_row_has_no_deactivation_date(conn: AsyncConnection) -> None:
    gid, pid = await _group(conn), await new_permission(conn)
    mapping = await scalar(
        conn,
        "INSERT INTO onboard.auth_group_permission (group_uid, permission_uid) VALUES (:g, :p) RETURNING uid",
        g=gid,
        p=pid,
    )
    for table, uid in (
        ("auth_group", gid),
        ("auth_permission", pid),
        ("auth_group_permission", mapping),
    ):
        assert await _deactivated_at(conn, table, str(uid)) is None


async def test_deactivating_sets_the_date_and_reactivating_clears_it(conn: AsyncConnection) -> None:
    gid, pid = await _group(conn), await new_permission(conn)
    mapping = str(
        await scalar(
            conn,
            "INSERT INTO onboard.auth_group_permission (group_uid, permission_uid) VALUES (:g, :p) RETURNING uid",
            g=gid,
            p=pid,
        )
    )
    for table, uid in (
        ("auth_group", gid),
        ("auth_permission", pid),
        ("auth_group_permission", mapping),
    ):
        await conn.execute(
            text(f"UPDATE onboard.{table} SET is_active = false WHERE uid = :u"), {"u": uid}
        )
        first = await _deactivated_at(conn, table, uid)
        assert first is not None
        # a later edit of an inactive row keeps the original date
        await conn.execute(
            text(f"UPDATE onboard.{table} SET updated_by = NULL WHERE uid = :u"), {"u": uid}
        )
        assert await _deactivated_at(conn, table, uid) == first
        await conn.execute(
            text(f"UPDATE onboard.{table} SET is_active = true WHERE uid = :u"), {"u": uid}
        )
        assert await _deactivated_at(conn, table, uid) is None


async def test_a_row_inserted_inactive_gets_a_date(conn: AsyncConnection) -> None:
    gid = await scalar(
        conn,
        "INSERT INTO onboard.auth_group (group_name, role_type, is_active) VALUES ('softdel:off', 'internal', false) RETURNING uid",
    )
    assert await _deactivated_at(conn, "auth_group", str(gid)) is not None


async def test_the_database_refuses_a_date_that_disagrees_with_the_flag(
    conn: AsyncConnection,
) -> None:
    # the trigger fills the date from the flag, so a disagreement can only come from the constraint
    # being bypassed: check the constraints exist by name and are enforced
    for table in ("auth_group", "auth_permission", "auth_group_permission", "user_group"):
        name = f"{table}_deactivated_ck"
        found = await scalar(
            conn,
            "SELECT count(*) FROM pg_constraint WHERE conname = :n AND conrelid = ('onboard.' || :t)::regclass",
            n=name,
            t=table,
        )
        assert found == 1
    gid = await _group(conn)
    await conn.execute(
        text("ALTER TABLE onboard.auth_group DISABLE TRIGGER auth_group_set_deactivated_at")
    )
    await must_fail(
        conn,
        "UPDATE onboard.auth_group SET is_active = false WHERE uid = :g",
        "auth_group_deactivated_ck",
        g=gid,
    )


async def test_an_import_switches_a_revoked_assignment_back_on(conn: AsyncConnection) -> None:
    """The statement of ``session_login.user_import`` for a staff row: insert, or revive a revoked one."""
    staff = await new_user(conn, "internal", INTERNAL_TENANT, email="softdel@example.com")
    gid = await _group(conn)
    sql = (
        "INSERT INTO onboard.user_group (user_uid, group_uid, tenant_uid) VALUES (:u, :g, :t) "
        "ON CONFLICT (user_uid, group_uid, tenant_uid) "
        "DO UPDATE SET is_active = true WHERE NOT onboard.user_group.is_active "
        "RETURNING uid"
    )
    params = {"u": staff, "g": gid, "t": INTERNAL_TENANT}
    uid = (await conn.execute(text(sql), params)).scalar_one()
    await conn.execute(
        text("UPDATE onboard.user_group SET is_active = false WHERE uid = :u"), {"u": uid}
    )
    assert await _deactivated_at(conn, "user_group", str(uid)) is not None
    assert (await conn.execute(text(sql), params)).scalar_one() == uid  # same row, back on
    assert await _deactivated_at(conn, "user_group", str(uid)) is None
    assert (await conn.execute(text(sql), params)).first() is None  # already active: nothing to do
