# ruff: noqa: E501
"""Groups, permissions and the mappings between them."""

from __future__ import annotations

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection
from testing.helpers import (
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
        "INSERT INTO onboard.auth_group (group_name, role_type) VALUES ('onboarding:admin', 'internal') RETURNING uid",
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
    assert (
        await scalar(
            conn, "SELECT count(*) FROM onboard.auth_group_permission WHERE group_uid = :g", g=gid
        )
        == 0
    )


async def test_group_name_and_permission_code_are_unique_and_case_sensitive(
    conn: AsyncConnection,
) -> None:
    await conn.execute(
        text("INSERT INTO onboard.auth_group (group_name, role_type) VALUES ('Admins', 'internal')")
    )
    await conn.execute(
        text("INSERT INTO onboard.auth_group (group_name, role_type) VALUES ('admins', 'internal')")
    )  # different
    await must_fail(
        conn,
        "INSERT INTO onboard.auth_group (group_name, role_type) VALUES ('Admins', 'internal')",
        "auth_group_name_uk",
    )
    await conn.execute(text("INSERT INTO onboard.auth_permission (code) VALUES ('a.b')"))
    await must_fail(
        conn, "INSERT INTO onboard.auth_permission (code) VALUES ('a.b')", "auth_permission_code_uk"
    )


async def test_user_group_is_unique_per_triple_staff_only_and_needs_membership(
    conn: AsyncConnection,
) -> None:
    internal = await new_user(conn, "internal", INTERNAL_TENANT, "i@example.com")
    customer_tenant = await new_tenant(conn)
    external = await new_user(conn, "external", customer_tenant)
    gid = await scalar(
        conn,
        "INSERT INTO onboard.auth_group (group_name, role_type) VALUES ('t.role', 'internal') RETURNING uid",
    )
    insert = "INSERT INTO onboard.user_group (user_uid, group_uid, tenant_uid) VALUES (:u, :g, :t)"
    await conn.execute(text(insert), {"u": internal, "g": gid, "t": INTERNAL_TENANT})
    await must_fail(conn, insert, "user_group_triple_uk", u=internal, g=gid, t=INTERNAL_TENANT)
    # an external user cannot hold a role
    await must_fail(conn, insert, "user_group_user_fk", u=external, g=gid, t=customer_tenant)
    # a role in a tenant the user does not belong to
    await must_fail(conn, insert, "user_group_membership_fk", u=internal, g=gid, t=customer_tenant)


async def test_an_assigned_group_cannot_be_deleted(conn: AsyncConnection) -> None:
    internal = await new_user(conn, "internal", INTERNAL_TENANT, "i@example.com")
    gid = await scalar(
        conn,
        "INSERT INTO onboard.auth_group (group_name, role_type) VALUES ('t.role', 'internal') RETURNING uid",
    )
    await conn.execute(
        text(
            "INSERT INTO onboard.user_group (user_uid, group_uid, tenant_uid) VALUES (:u, :g, :t)"
        ),
        {"u": internal, "g": gid, "t": INTERNAL_TENANT},
    )
    await must_fail(
        conn, "DELETE FROM onboard.auth_group WHERE uid = :g", "user_group_group_fk", g=gid
    )
