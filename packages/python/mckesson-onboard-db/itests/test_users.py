# ruff: noqa: E501
"""Users and their Okta details."""

from __future__ import annotations

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection
from testing.helpers import (
    INTERNAL_TENANT,
    must_fail,
    new_tenant,
    new_user,
    scalar,
)


async def test_internal_user_in_the_internal_tenant_and_external_in_a_customer_tenant(
    conn: AsyncConnection,
) -> None:
    internal = await new_user(conn, "internal", INTERNAL_TENANT)
    external = await new_user(conn, "external", await new_tenant(conn), "c@example.com")
    assert internal != external


async def test_user_table_no_longer_has_the_identity_provider_columns(
    conn: AsyncConnection,
) -> None:
    columns = (
        await conn.execute(
            text(
                "SELECT column_name FROM information_schema.columns "
                "WHERE table_schema = 'onboard' AND table_name = 'user'"
            )
        )
    ).scalars()
    assert not {"idp_issuer", "idp_user_id"} & set(columns)


async def test_same_okta_user_cannot_be_linked_to_two_users(conn: AsyncConnection) -> None:
    tenant = await new_tenant(conn)
    first = await new_user(conn, "external", tenant, "a@example.com")
    second = await new_user(conn, "external", tenant, "b@example.com")
    insert = (
        "INSERT INTO onboard.user_addon_info (user_uid, okta_login, okta_user_id) "
        "VALUES (:u, :e, '00u1')"
    )
    await conn.execute(text(insert), {"u": first, "e": "a@example.com"})
    await must_fail(
        conn,
        insert,
        "user_addon_info_okta_user_id_idx",
        u=second,
        e="b@example.com",
    )


async def test_users_without_an_okta_id_may_share_null(conn: AsyncConnection) -> None:
    tenant = await new_tenant(conn)
    for email in ("a@example.com", "b@example.com"):
        uid = await new_user(conn, "external", tenant, email)
        await conn.execute(
            text("INSERT INTO onboard.user_addon_info (user_uid, okta_login) VALUES (:u, :e)"),
            {"u": uid, "e": email},
        )


async def test_external_user_can_have_okta_details_once(conn: AsyncConnection) -> None:
    uid = await new_user(conn, "external", await new_tenant(conn))
    await conn.execute(
        text(
            "INSERT INTO onboard.user_addon_info (user_uid, okta_login) VALUES (:u, 'a@example.com')"
        ),
        {"u": uid},
    )
    await must_fail(
        conn,
        "INSERT INTO onboard.user_addon_info (user_uid, okta_login) VALUES (:u, 'again@example.com')",
        "user_addon_info_user_uk",
        u=uid,
    )


async def test_internal_user_cannot_have_okta_details(conn: AsyncConnection) -> None:
    uid = await new_user(conn, "internal", INTERNAL_TENANT)
    await must_fail(
        conn,
        "INSERT INTO onboard.user_addon_info (user_uid, okta_login) VALUES (:u, 'a@example.com')",
        "user_addon_info_user_fk",
        u=uid,
    )


async def test_bad_sync_state_is_rejected(conn: AsyncConnection) -> None:
    uid = await new_user(conn, "external", await new_tenant(conn))
    await must_fail(
        conn,
        "INSERT INTO onboard.user_addon_info (user_uid, okta_login, sync_state) VALUES (:u, 'a', 'weird')",
        "user_addon_info_sync_ck",
        u=uid,
    )


async def test_deleting_a_user_removes_okta_details_and_role_assignments(
    conn: AsyncConnection,
) -> None:
    ext = await new_user(conn, "external", await new_tenant(conn))
    await conn.execute(
        text("INSERT INTO onboard.user_addon_info (user_uid, okta_login) VALUES (:u, 'a')"),
        {"u": ext},
    )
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
    await conn.execute(
        text('DELETE FROM onboard."user" WHERE uid IN (:a, :b)'), {"a": ext, "b": internal}
    )
    assert await scalar(conn, "SELECT count(*) FROM onboard.user_addon_info") == 0
    assert await scalar(conn, "SELECT count(*) FROM onboard.user_group") == 0


async def test_an_invited_user_is_allowed(conn: AsyncConnection) -> None:
    uid = await new_user(
        conn, "external", await new_tenant(conn), "i@example.com", status="invited"
    )
    assert (
        await scalar(conn, 'SELECT status FROM onboard."user" WHERE uid = :u', u=uid) == "invited"
    )


async def test_one_external_user_per_email_ignoring_case(conn: AsyncConnection) -> None:
    tenant = await new_tenant(conn)
    await new_user(conn, "external", tenant, "Dr.Patel@example.com")
    await must_fail(
        conn,
        'INSERT INTO onboard."user" (user_type, email, display_name) '
        "VALUES ('external', 'dr.patel@EXAMPLE.com', 'Dup')",
        "user_external_email_idx",
    )
