"""onboard.user_tenant: one user in several tenants, and the rules that keep the types matched."""

from __future__ import annotations

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine
from testing.helpers import (
    INTERNAL_TENANT,
    PS_TENANT,
    SES_TENANT,
    UNASSIGNED_TENANT,
    column,
    link_tenant,
    must_fail,
    new_tenant,
    new_user,
    scalar,
    set_primary,
)


async def test_one_user_can_belong_to_several_tenants(conn: AsyncConnection) -> None:
    first = await new_tenant(conn, "FIRST")
    second = await new_tenant(conn, "SECOND")
    uid = await new_user(conn, "external", first, "multi@example.com")
    await set_primary(conn, uid)
    await link_tenant(conn, uid, second)
    assert set(
        await column(
            conn, "SELECT tenant_uid::text FROM onboard.user_tenant WHERE user_uid = :u", u=uid
        )
    ) == {first, second}


async def test_one_tenant_can_have_several_users(conn: AsyncConnection) -> None:
    tenant = await new_tenant(conn)
    await new_user(conn, "external", tenant, "a@example.com")
    await new_user(conn, "external", tenant, "b@example.com")
    assert (
        await scalar(
            conn, "SELECT count(*) FROM onboard.user_tenant WHERE tenant_uid = :t", t=tenant
        )
        == 2
    )


async def test_the_same_membership_cannot_be_recorded_twice(conn: AsyncConnection) -> None:
    tenant = await new_tenant(conn)
    uid = await new_user(conn, "external", tenant)
    await must_fail(
        conn,
        "INSERT INTO onboard.user_tenant (user_uid, tenant_uid) VALUES (:u, :t)",
        "user_tenant_pair_uk",
        u=uid,
        t=tenant,
    )


async def test_an_external_user_cannot_join_the_internal_tenant(conn: AsyncConnection) -> None:
    uid = await new_user(conn, "external", await new_tenant(conn))
    await must_fail(
        conn,
        "INSERT INTO onboard.user_tenant (user_uid, tenant_uid) VALUES (:u, :t)",
        "A external user cannot belong to a internal tenant",
        u=uid,
        t=INTERNAL_TENANT,
    )


async def test_an_internal_user_cannot_join_a_customer_tenant(conn: AsyncConnection) -> None:
    uid = await new_user(conn, "internal", INTERNAL_TENANT, "staff@example.com")
    await must_fail(
        conn,
        "INSERT INTO onboard.user_tenant (user_uid, tenant_uid) VALUES (:u, :t)",
        "A internal user cannot belong to a external tenant",
        u=uid,
        t=await new_tenant(conn),
    )


async def test_moving_a_membership_to_a_tenant_of_the_wrong_type_is_rejected(
    conn: AsyncConnection,
) -> None:
    uid = await new_user(conn, "external", await new_tenant(conn), "a@example.com")
    await must_fail(
        conn,
        "UPDATE onboard.user_tenant SET tenant_uid = :t WHERE user_uid = :u",
        "cannot belong to a",
        u=uid,
        t=INTERNAL_TENANT,
    )


async def test_a_user_with_memberships_cannot_change_type(conn: AsyncConnection) -> None:
    uid = await new_user(conn, "external", await new_tenant(conn), "a@example.com")
    await must_fail(
        conn,
        "UPDATE onboard.\"user\" SET user_type = 'internal' WHERE uid = :u",
        "cannot change type",
        u=uid,
    )


async def test_a_user_without_memberships_can_still_be_edited(conn: AsyncConnection) -> None:
    await conn.execute(
        text(
            'INSERT INTO onboard."user" (user_type, email, display_name) '
            "VALUES ('external', 'free@example.com', 'F')"
        )
    )
    await conn.execute(
        text("UPDATE onboard.\"user\" SET user_type = 'internal' WHERE email = 'free@example.com'")
    )


async def test_a_tenant_with_members_cannot_change_type(conn: AsyncConnection) -> None:
    tenant = await new_tenant(conn)
    await new_user(conn, "external", tenant)
    await must_fail(
        conn,
        "UPDATE onboard.tenant SET tenant_type = 'internal' WHERE uid = :t",
        "cannot change type",  # a BEFORE trigger: it fires ahead of the reserved-uid CHECK
        t=tenant,
    )


async def test_deleting_a_user_removes_their_memberships(conn: AsyncConnection) -> None:
    tenant = await new_tenant(conn)
    uid = await new_user(conn, "external", tenant)
    await set_primary(conn, uid)
    await link_tenant(conn, uid, await new_tenant(conn, "SECOND"))
    await conn.execute(text('DELETE FROM onboard."user" WHERE uid = :u'), {"u": uid})
    assert (
        await scalar(conn, "SELECT count(*) FROM onboard.user_tenant WHERE user_uid = :u", u=uid)
        == 0
    )
    assert (
        await scalar(conn, "SELECT count(*) FROM onboard.tenant WHERE uid = :t", t=tenant) == 1
    )  # the tenants stay


async def test_a_tenant_with_members_cannot_be_deleted(conn: AsyncConnection) -> None:
    tenant = await new_tenant(conn)
    await new_user(conn, "external", tenant)
    await must_fail(
        conn, "DELETE FROM onboard.tenant WHERE uid = :t", "user_tenant_tenant_fk", t=tenant
    )


async def test_a_membership_needs_a_real_user_and_tenant(conn: AsyncConnection) -> None:
    tenant = await new_tenant(conn)
    uid = await new_user(conn, "external", tenant)
    await must_fail(
        conn,
        "INSERT INTO onboard.user_tenant (user_uid, tenant_uid) VALUES (gen_random_uuid(), :t)",
        "user_tenant_user_fk",
        t=tenant,
    )
    await must_fail(
        conn,
        "INSERT INTO onboard.user_tenant (user_uid, tenant_uid) VALUES (:u, gen_random_uuid())",
        "user_tenant_tenant_fk",
        u=uid,
    )


async def test_retention_days_must_be_positive(conn: AsyncConnection) -> None:
    tenant = await new_tenant(conn)
    uid = await new_user(conn, "external", tenant)
    await must_fail(
        conn,
        "UPDATE onboard.user_tenant SET retention_days = 0 WHERE user_uid = :u",
        "user_tenant_retention_days_ck",
        u=uid,
    )


async def test_updated_at_moves_when_a_membership_changes(engine: AsyncEngine) -> None:
    # now() is frozen inside a transaction, so this needs two committed ones.
    async with engine.begin() as c:
        tenant = await new_tenant(c, "CLOCKT")
        uid = await new_user(c, "external", tenant, "clock-link@example.com")
    try:
        async with engine.begin() as c:
            await c.execute(
                text("UPDATE onboard.user_tenant SET retention_days = 30 WHERE user_uid = :u"),
                {"u": uid},
            )
        async with engine.connect() as c:
            moved = await scalar(
                c,
                "SELECT updated_at > created_at FROM onboard.user_tenant WHERE user_uid = :u",
                u=uid,
            )
        assert moved is True
    finally:
        async with engine.begin() as c:
            await c.execute(text('DELETE FROM onboard."user" WHERE uid = :u'), {"u": uid})
            await c.execute(text("DELETE FROM onboard.tenant WHERE uid = :t"), {"t": tenant})


async def test_a_non_primary_external_user_can_belong_to_a_second_tenant(
    conn: AsyncConnection,
) -> None:
    """MPL971_0001 dropped the "only a primary user" rule: a contact can have several sites."""
    first, second = await new_tenant(conn, "FIRST"), await new_tenant(conn, "SECOND")
    uid = await new_user(conn, "external", first, "solo@example.com")
    await set_primary(conn, uid, primary=False)
    await link_tenant(conn, uid, second)
    assert (
        await scalar(conn, "SELECT count(*) FROM onboard.user_tenant WHERE user_uid = :u", u=uid)
        == 2
    )


async def test_an_external_user_with_no_okta_row_can_belong_to_a_second_tenant(
    conn: AsyncConnection,
) -> None:
    first, second = await new_tenant(conn, "FIRST"), await new_tenant(conn, "SECOND")
    uid = await new_user(conn, "external", first, "norow@example.com")
    await link_tenant(conn, uid, second)
    assert (
        await scalar(conn, "SELECT count(*) FROM onboard.user_tenant WHERE user_uid = :u", u=uid)
        == 2
    )


async def test_the_unassigned_placeholder_does_not_count_as_a_tenant(conn: AsyncConnection) -> None:
    """An invited user waits in UNASSIGNED and is then given a real tenant."""
    uid = await new_user(conn, "external", UNASSIGNED_TENANT, "parked@example.com")
    await set_primary(conn, uid, primary=False)
    await link_tenant(conn, uid, await new_tenant(conn, "REAL"))
    assert (
        await scalar(conn, "SELECT count(*) FROM onboard.user_tenant WHERE user_uid = :u", u=uid)
        == 2
    )


async def test_several_primary_users_can_share_a_tenant(conn: AsyncConnection) -> None:
    """is_primary is a flag of the user, not a seat of the tenant: nothing limits it to one."""
    tenant = await new_tenant(conn, "SHARED")
    for email in ("lead1@example.com", "lead2@example.com", "lead3@example.com"):
        uid = await new_user(conn, "external", tenant, email)
        await set_primary(conn, uid, primary=True, login=email)
    count = await scalar(
        conn,
        "SELECT count(*) FROM onboard.user_addon_info a "
        "JOIN onboard.user_tenant ut ON ut.user_uid = a.user_uid "
        "WHERE ut.tenant_uid = :t AND a.is_primary",
        t=tenant,
    )
    assert count == 3


async def test_a_user_with_several_tenants_can_be_made_non_primary(
    conn: AsyncConnection,
) -> None:
    first, second = await new_tenant(conn, "FIRST"), await new_tenant(conn, "SECOND")
    uid = await new_user(conn, "external", first, "boss@example.com")
    await set_primary(conn, uid)
    await link_tenant(conn, uid, second)
    await conn.execute(
        text("UPDATE onboard.user_addon_info SET is_primary = false WHERE user_uid = :u"),
        {"u": uid},
    )
    assert (
        await scalar(
            conn, "SELECT is_primary FROM onboard.user_addon_info WHERE user_uid = :u", u=uid
        )
        is False
    )


async def test_a_primary_user_with_one_tenant_can_be_demoted(conn: AsyncConnection) -> None:
    uid = await new_user(conn, "external", await new_tenant(conn, "FIRST"), "one@example.com")
    await set_primary(conn, uid)
    await conn.execute(
        text("UPDATE onboard.user_addon_info SET is_primary = false WHERE user_uid = :u"),
        {"u": uid},
    )
    assert (
        await scalar(
            conn, "SELECT is_primary FROM onboard.user_addon_info WHERE user_uid = :u", u=uid
        )
        is False
    )


async def test_an_internal_user_can_belong_to_several_internal_tenants(
    conn: AsyncConnection,
) -> None:
    uid = await new_user(conn, "internal", INTERNAL_TENANT, "staff@example.com")
    await link_tenant(conn, uid, PS_TENANT)
    await link_tenant(conn, uid, SES_TENANT)
    assert set(
        await column(
            conn, "SELECT tenant_uid::text FROM onboard.user_tenant WHERE user_uid = :u", u=uid
        )
    ) == {INTERNAL_TENANT, PS_TENANT, SES_TENANT}
