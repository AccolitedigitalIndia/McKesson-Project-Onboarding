# ruff: noqa: E501
"""Users and their Okta details."""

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


async def test_internal_user_in_the_internal_tenant_and_external_in_a_customer_tenant(
    conn: AsyncConnection,
) -> None:
    internal = await new_user(conn, "internal", INTERNAL_TENANT)
    external = await new_user(conn, "external", await new_tenant(conn), "c@example.com")
    assert internal != external


async def test_same_okta_user_cannot_exist_twice(conn: AsyncConnection) -> None:
    ids = {"idp_issuer": "https://okta.example/oauth2/x", "idp_user_id": "00u1"}
    await new_user(conn, "internal", INTERNAL_TENANT, "a@example.com", **ids)
    await must_fail(
        conn,
        'INSERT INTO onboard."user" (user_type, tenant_uid, email, display_name, idp_issuer, idp_user_id) '
        f"VALUES ('internal', '{INTERNAL_TENANT}', 'z@example.com', 'Z', :i, :u)",
        "user_idp_uk",
        i=ids["idp_issuer"],
        u=ids["idp_user_id"],
    )


async def test_unbound_users_may_share_null_idp_ids(conn: AsyncConnection) -> None:
    await new_user(conn, "internal", INTERNAL_TENANT, "a@example.com")
    await new_user(conn, "internal", INTERNAL_TENANT, "b@example.com")


async def test_issuer_without_user_id_is_rejected(conn: AsyncConnection) -> None:
    await must_fail(
        conn,
        'INSERT INTO onboard."user" (user_type, tenant_uid, email, display_name, idp_issuer) '
        f"VALUES ('internal', '{INTERNAL_TENANT}', 'a@example.com', 'A', 'https://okta.example')",
        "user_idp_pair_ck",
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


async def test_deleting_a_user_removes_okta_details_and_direct_grants(
    conn: AsyncConnection,
) -> None:
    ext = await new_user(conn, "external", await new_tenant(conn))
    await conn.execute(
        text("INSERT INTO onboard.user_addon_info (user_uid, okta_login) VALUES (:u, 'a')"),
        {"u": ext},
    )
    internal = await new_user(conn, "internal", INTERNAL_TENANT, "i@example.com")
    pid = await new_permission(conn)
    await conn.execute(
        text("INSERT INTO onboard.user_permission (user_uid, permission_uid) VALUES (:u, :p)"),
        {"u": internal, "p": pid},
    )
    await conn.execute(
        text('DELETE FROM onboard."user" WHERE uid IN (:a, :b)'), {"a": ext, "b": internal}
    )
    assert await scalar(conn, "SELECT count(*) FROM onboard.user_addon_info") == 0
    assert await scalar(conn, "SELECT count(*) FROM onboard.user_permission") == 0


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
        'INSERT INTO onboard."user" (user_type, tenant_uid, email, display_name) '
        f"VALUES ('external', '{tenant}', 'dr.patel@EXAMPLE.com', 'Dup')",
        "user_external_email_idx",
    )
