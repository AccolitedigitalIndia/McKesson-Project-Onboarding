"""load_permission_codes: the one shared query that turns a user into permission codes."""

from __future__ import annotations

import uuid
from collections.abc import AsyncIterator

import pytest
import pytest_asyncio
from mckesson_db.access import load_permission_codes, load_staff_access, load_staff_tenants
from mckesson_db.constants import INTERNAL_TENANT_UID, PROVIDER_SOLUTIONS_TENANT_UID
from mckesson_db.permission_matrix import ROLES, VISIBILITY_ROLES
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncSession
from testing.helpers import grant_matrix, link_tenant, new_tenant, new_user, scalar

INTERNAL_TENANT = str(INTERNAL_TENANT_UID)


@pytest_asyncio.fixture
async def session(conn: AsyncConnection) -> AsyncIterator[AsyncSession]:
    async with AsyncSession(
        bind=conn, join_transaction_mode="create_savepoint", expire_on_commit=False
    ) as s:
        yield s


@pytest_asyncio.fixture(autouse=True)
async def matrix(conn: AsyncConnection) -> None:
    """The migrated roles hold no permissions (ROLE_0001): grant the matrix for these tests."""
    await grant_matrix(conn)


async def staff_with_roles(conn: AsyncConnection, *roles: str, email: str = "s@example.com") -> str:
    uid = await new_user(conn, "internal", INTERNAL_TENANT, email)
    for role in roles:
        await conn.execute(
            text(
                "INSERT INTO onboard.user_group (user_uid, group_uid, tenant_uid) "
                "SELECT :u, uid, :t FROM onboard.auth_group WHERE group_name = :g"
            ),
            {"u": uid, "t": INTERNAL_TENANT, "g": role},
        )
    return uid


async def codes(session: AsyncSession, uid: str, user_type: str) -> frozenset[str]:
    return await load_permission_codes(session, uuid.UUID(uid), user_type)


@pytest.mark.parametrize("role", sorted(r for r in ROLES if r not in ("primary", "secondary")))
async def test_staff_codes_match_matrix_for_each_role(
    conn: AsyncConnection, session: AsyncSession, role: str
) -> None:
    uid = await staff_with_roles(conn, role)
    held = await codes(session, uid, "internal")
    if role == "portal.admin":  # keeps what migration 0008 gave it, on top of the matrix
        assert ROLES[role] <= held
    else:
        # ROLE_0005 maps the view-all code to the onboarding team lead (VIS_0001 skipped it)
        assert held == ROLES[role] | VISIBILITY_ROLES.get(role, frozenset())


async def test_union_of_roles(conn: AsyncConnection, session: AsyncSession) -> None:
    uid = await staff_with_roles(conn, "credit.specialist", "onboarding.specialist")
    assert await codes(session, uid, "internal") == (
        ROLES["credit.specialist"] | ROLES["onboarding.specialist"]
    )


async def test_inactive_role_grants_nothing(conn: AsyncConnection, session: AsyncSession) -> None:
    uid = await staff_with_roles(conn, "credit.specialist", "onboarding.specialist")
    await conn.execute(
        text(
            "UPDATE onboard.auth_group SET is_active = false WHERE group_name = 'credit.specialist'"
        )
    )
    assert await codes(session, uid, "internal") == ROLES["onboarding.specialist"]
    await conn.execute(
        text("UPDATE onboard.auth_permission SET is_active = false WHERE code = 'queue.view_own'")
    )
    assert "queue.view_own" not in await codes(session, uid, "internal")


async def test_external_primary_and_secondary_get_wizard_access(
    conn: AsyncConnection, session: AsyncSession
) -> None:
    tenant = await new_tenant(conn)
    for email, is_primary, role in (
        ("p@example.com", True, "primary"),
        ("s@example.com", False, "secondary"),
    ):
        uid = await new_user(conn, "external", tenant, email)
        await conn.execute(
            text(
                "INSERT INTO onboard.user_addon_info (user_uid, okta_login, is_primary) "
                "VALUES (:u, :e, :p)"
            ),
            {"u": uid, "e": email, "p": is_primary},
        )
        # 241224-04-WF_ReleaseV2.4 maps more permissions to the customer roles than the matrix lists
        assert ROLES[role] <= await codes(session, uid, "external")
    for role in ("primary", "secondary"):
        active_groups = await scalar(
            conn,
            f"SELECT count(*) FROM onboard.auth_group WHERE group_name = '{role}' AND is_active",
        )
        assert active_groups == 1


async def test_an_external_user_with_no_addon_info_has_no_permission(
    conn: AsyncConnection, session: AsyncSession
) -> None:
    tenant = await new_tenant(conn)
    uid = await new_user(conn, "external", tenant, "n@example.com")  # no user_addon_info row
    assert await codes(session, uid, "external") == frozenset()


async def test_a_customer_with_several_tenants_and_no_addon_info_has_no_permission(
    conn: AsyncConnection, session: AsyncSession
) -> None:
    """Any customer may have several tenants (MPL971_0001), but the flag that decides their role
    is per user and lives on user_addon_info: with no row they hold nothing, on every tenant."""
    first, second = await new_tenant(conn, "SITE_A"), await new_tenant(conn, "SITE_B")
    uid = await new_user(conn, "external", first, "multi@example.com")
    await link_tenant(conn, uid, second)
    assert await codes(session, uid, "external") == frozenset()


async def test_a_customer_with_several_tenants_has_one_role_on_all_of_them(
    conn: AsyncConnection, session: AsyncSession
) -> None:
    """is_primary is per user, not per tenant: a secondary contact is secondary at every site."""
    first, second = await new_tenant(conn, "SITE_A"), await new_tenant(conn, "SITE_B")
    uid = await new_user(conn, "external", first, "multi@example.com")
    await link_tenant(conn, uid, second)
    await conn.execute(
        text(
            "INSERT INTO onboard.user_addon_info (user_uid, okta_login, is_primary) "
            "VALUES (:u, 'multi@example.com', false)"
        ),
        {"u": uid},
    )
    assert ROLES["secondary"] <= await codes(session, uid, "external")


async def test_unknown_user_returns_empty(session: AsyncSession) -> None:
    assert await load_permission_codes(session, uuid.uuid4(), "internal") == frozenset()
    assert await load_permission_codes(session, uuid.uuid4(), "external") == frozenset()


async def give_role(conn: AsyncConnection, uid: str, role: str, tenant: str) -> None:
    await conn.execute(
        text(
            "INSERT INTO onboard.user_group (user_uid, group_uid, tenant_uid) "
            "SELECT :u, uid, :t FROM onboard.auth_group WHERE group_name = :g"
        ),
        {"u": uid, "t": tenant, "g": role},
    )


async def test_roles_in_two_internal_tenants_are_added_together(
    conn: AsyncConnection, session: AsyncSession
) -> None:
    ps = str(PROVIDER_SOLUTIONS_TENANT_UID)
    uid = await staff_with_roles(conn, "credit.specialist")
    await link_tenant(conn, uid, ps)
    await give_role(conn, uid, "onboarding.specialist", ps)
    assert await codes(session, uid, "internal") == (
        ROLES["credit.specialist"] | ROLES["onboarding.specialist"]
    )
    both = [INTERNAL_TENANT_UID, PROVIDER_SOLUTIONS_TENANT_UID]
    access = await load_staff_access(session, uuid.UUID(uid), both)
    assert access.groups == ("credit.specialist", "onboarding.specialist")


async def test_access_can_still_be_read_for_one_tenant(
    conn: AsyncConnection, session: AsyncSession
) -> None:
    ps = str(PROVIDER_SOLUTIONS_TENANT_UID)
    uid = await staff_with_roles(conn, "credit.specialist")
    await link_tenant(conn, uid, ps)
    await give_role(conn, uid, "onboarding.specialist", ps)
    only_ps = await load_staff_access(session, uuid.UUID(uid), PROVIDER_SOLUTIONS_TENANT_UID)
    assert only_ps.groups == ("onboarding.specialist",)


async def test_no_tenants_means_no_access(conn: AsyncConnection, session: AsyncSession) -> None:
    uid = await staff_with_roles(conn, "credit.specialist")
    assert (await load_staff_access(session, uuid.UUID(uid), [])).permissions == ()


async def test_a_disabled_internal_tenant_grants_nothing(
    conn: AsyncConnection, session: AsyncSession
) -> None:
    other = str(
        await scalar(
            conn,
            "INSERT INTO onboard.tenant (tenant_code, tenant_type, name) "
            "VALUES ('OTHER','internal','Other') RETURNING uid",
        )
    )
    uid = await staff_with_roles(conn, "credit.specialist")
    await link_tenant(conn, uid, other)
    await give_role(conn, uid, "onboarding.specialist", other)
    assert ROLES["onboarding.specialist"] <= await codes(session, uid, "internal")
    await conn.execute(
        text("UPDATE onboard.tenant SET status = 'disabled' WHERE uid = :t"), {"t": other}
    )
    assert await codes(session, uid, "internal") == ROLES["credit.specialist"]


async def test_load_staff_tenants_lists_active_internal_tenants_by_code(
    conn: AsyncConnection, session: AsyncSession
) -> None:
    uid = await staff_with_roles(conn, "credit.specialist")
    await link_tenant(conn, uid, str(PROVIDER_SOLUTIONS_TENANT_UID))
    tenants = await load_staff_tenants(session, uuid.UUID(uid))
    assert [(t.code, t.name) for t in tenants] == [
        ("MCKESSON", "McKesson"),
        ("PS", "Provider Solutions"),
    ]
