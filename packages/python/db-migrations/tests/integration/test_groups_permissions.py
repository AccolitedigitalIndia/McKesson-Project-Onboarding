# ruff: noqa: E501
"""Groups, permissions and the mappings between them."""

from __future__ import annotations

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection

from tests.helpers import (
    INTERNAL_TENANT,
    must_fail,
    new_permission,
    new_tenant,
    new_user,
    scalar,
)


async def test_group_permission_mapping_and_cascade_rules(conn: AsyncConnection) -> None:
    gid = await scalar(
        conn,
        "INSERT INTO onboard.auth_group (group_name) VALUES ('onboarding:admin') RETURNING uid",
    )
    pid = await new_permission(conn)
    await conn.execute(
        text(
            "INSERT INTO onboard.auth_group_permission (group_uid, permission_uid) VALUES (:g, :p)"
        ),
        {"g": gid, "p": pid},
    )
    await must_fail(
        conn,
        "INSERT INTO onboard.auth_group_permission (group_uid, permission_uid) VALUES (:g, :p)",
        "auth_group_permission_pair_uk",
        g=gid,
        p=pid,
    )
    # a mapped permission cannot be deleted: deactivate it instead
    await must_fail(
        conn,
        "DELETE FROM onboard.auth_permission WHERE uid = :p",
        "auth_group_permission_permission_fk",
        p=pid,
    )
    # deleting the group takes its mappings with it
    await conn.execute(text("DELETE FROM onboard.auth_group WHERE uid = :g"), {"g": gid})
    assert await scalar(conn, "SELECT count(*) FROM onboard.auth_group_permission") == 0


async def test_group_name_and_permission_code_are_unique_and_case_sensitive(
    conn: AsyncConnection,
) -> None:
    await conn.execute(text("INSERT INTO onboard.auth_group (group_name) VALUES ('Admins')"))
    await conn.execute(
        text("INSERT INTO onboard.auth_group (group_name) VALUES ('admins')")
    )  # different
    await must_fail(
        conn, "INSERT INTO onboard.auth_group (group_name) VALUES ('Admins')", "auth_group_name_uk"
    )
    await conn.execute(text("INSERT INTO onboard.auth_permission (code) VALUES ('a.b')"))
    await must_fail(
        conn, "INSERT INTO onboard.auth_permission (code) VALUES ('a.b')", "auth_permission_code_uk"
    )


async def test_direct_permission_is_unique_per_user_and_internal_only(
    conn: AsyncConnection,
) -> None:
    internal = await new_user(conn, "internal", INTERNAL_TENANT, "i@example.com")
    external = await new_user(conn, "external", await new_tenant(conn))
    pid = await new_permission(conn)
    await conn.execute(
        text("INSERT INTO onboard.user_permission (user_uid, permission_uid) VALUES (:u, :p)"),
        {"u": internal, "p": pid},
    )
    await must_fail(
        conn,
        "INSERT INTO onboard.user_permission (user_uid, permission_uid) VALUES (:u, :p)",
        "user_permission_pair_uk",
        u=internal,
        p=pid,
    )
    await must_fail(
        conn,
        "INSERT INTO onboard.user_permission (user_uid, permission_uid) VALUES (:u, :p)",
        "user_permission_user_fk",
        u=external,
        p=pid,
    )
