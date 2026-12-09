"""Migrations 0011, CCD_0001 and CCD_0002 seed the permission matrix; the database holds what the
matrix module says."""

from __future__ import annotations

from mckesson_db.permission_matrix import ACTIONS, ROLES
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine

from tests.helpers import ROOT_TENANT, alembic, column, scalar

_CODES_OF_ROLE = (
    "SELECT p.code FROM onboard.auth_permission p "
    "JOIN onboard.auth_group_permission gp ON gp.permission_uid = p.uid "
    "JOIN onboard.auth_group g ON g.uid = gp.group_uid WHERE g.group_name = :g"
)


async def test_every_permission_of_the_matrix_exists_and_is_active(conn: AsyncConnection) -> None:
    for code in ACTIONS:
        assert await scalar(
            conn, "SELECT is_active FROM onboard.auth_permission WHERE code = :c", c=code
        ), code


async def test_every_role_carries_what_the_matrix_says(conn: AsyncConnection) -> None:
    for role, codes in ROLES.items():
        held = set(await column(conn, _CODES_OF_ROLE, g=role))
        # portal.admin also keeps what 0008 gave it, so it may hold more than the matrix adds.
        assert codes <= held, f"{role} is missing {sorted(codes - held)}"
        if role != "portal.admin":
            assert held == codes, f"{role} holds more than the matrix says"


async def test_portal_admin_keeps_what_migration_0008_gave_it(conn: AsyncConnection) -> None:
    held = set(await column(conn, _CODES_OF_ROLE, g="portal.admin"))
    assert {"onboarding.view", "onboarding.review", "rules.edit", "roles.manage"} <= held


async def test_roles_left_out_of_the_document_do_not_exist_yet(conn: AsyncConnection) -> None:
    """Regulatory and the MDM / GPO Team Leads are not in the grid: not invented, so absent."""
    for role in ("regulatory.specialist", "regulatory.team_lead", "mdm.team_lead", "gpo.team_lead"):
        assert (
            await scalar(
                conn, "SELECT count(*) FROM onboard.auth_group WHERE group_name = :g", g=role
            )
            == 0
        ), role


async def test_downgrading_0011_removes_what_it_added_and_keeps_0008s_roles(
    engine: AsyncEngine,
) -> None:
    alembic("downgrade", "0010")
    try:
        async with engine.connect() as c:
            for role in ROLES:
                if role == "portal.admin":
                    continue
                assert (
                    await scalar(
                        c, "SELECT count(*) FROM onboard.auth_group WHERE group_name = :g", g=role
                    )
                    == 0
                ), role
            held = set(await column(c, _CODES_OF_ROLE, g="portal.admin"))
            assert held == {"roles.manage", "onboarding.view", "onboarding.review", "rules.edit"}
            assert (
                await scalar(
                    c, "SELECT count(*) FROM onboard.auth_permission WHERE code = 'queue.view_own'"
                )
                == 0
            )
    finally:
        alembic("upgrade", "head")


async def test_running_the_seed_twice_changes_nothing(engine: AsyncEngine) -> None:
    async with engine.connect() as c:
        before = await scalar(c, "SELECT count(*) FROM onboard.auth_group_permission")
    alembic("downgrade", "0010")
    alembic("upgrade", "head")
    async with engine.connect() as c:
        assert await scalar(c, "SELECT count(*) FROM onboard.auth_group_permission") == before


async def test_sales_replaces_the_credit_team_lead(conn: AsyncConnection) -> None:
    """CCD_0001 (MPL-943): Sales / Account Manager exists and is active; the Credit Team Lead is
    gone."""
    assert await scalar(
        conn, "SELECT is_active FROM onboard.auth_group WHERE group_name = 'sales.account_manager'"
    )
    assert set(await column(conn, _CODES_OF_ROLE, g="sales.account_manager")) == {
        "queue.view_own",
        "case.release",
    }
    assert (
        await scalar(
            conn, "SELECT count(*) FROM onboard.auth_group WHERE group_name = 'credit.team_lead'"
        )
        == 0
    )


async def test_downgrading_ccd_0001_puts_the_credit_team_lead_back(engine: AsyncEngine) -> None:
    """Back to MTIS_0001, the revision CCD_0001 follows: CCD_0002 and CCD_0001 are undone."""
    alembic("downgrade", "MTIS_0001")
    try:
        async with engine.connect() as c:
            assert await scalar(
                c, "SELECT is_active FROM onboard.auth_group WHERE group_name = 'credit.team_lead'"
            )
            assert set(await column(c, _CODES_OF_ROLE, g="credit.team_lead")) == {
                "queue.view_own",
                "queue.view_team",
                "signoff.business_unit",
                "task.reassign",
                "validation.override",
                "case.view_cross_team",
            }
            assert (
                await scalar(
                    c,
                    "SELECT count(*) FROM onboard.auth_group "
                    "WHERE group_name = 'sales.account_manager'",
                )
                == 0
            )
    finally:
        alembic("upgrade", "head")


# McKesson, the super tenant (its uid since MTIS_0001, which CCD_0001 follows).
_INTERNAL_TENANT = ROOT_TENANT


async def test_upgrading_ccd_0001_keeps_a_held_credit_team_lead_inactive_and_says_so(
    engine: AsyncEngine,
) -> None:
    """A person who holds the retired role keeps the row (inactive, no permissions) and the
    upgrade's output says how many people that is."""
    email = "holder.ccd0001@example.com"
    alembic("downgrade", "MTIS_0001")
    try:
        async with engine.begin() as c:
            await c.execute(
                text(
                    'INSERT INTO onboard."user" (user_type, email, display_name) '
                    "VALUES ('internal', :e, 'Holder')"
                ),
                {"e": email},
            )
            await c.execute(
                text(
                    "INSERT INTO onboard.user_tenant (user_uid, tenant_uid) "
                    'SELECT uid, :t FROM onboard."user" WHERE email = :e'
                ),
                {"e": email, "t": _INTERNAL_TENANT},
            )
            await c.execute(
                text(
                    "INSERT INTO onboard.user_group (user_uid, group_uid, tenant_uid) "
                    'SELECT u.uid, g.uid, :t FROM onboard."user" u, onboard.auth_group g '
                    "WHERE u.email = :e AND g.group_name = 'credit.team_lead'"
                ),
                {"e": email, "t": _INTERNAL_TENANT},
            )
        output = alembic("upgrade", "head")
        assert "role_retired_with_holders role=credit.team_lead holders=1" in output
        assert email not in output
        async with engine.connect() as c:
            assert (
                await scalar(
                    c,
                    "SELECT is_active FROM onboard.auth_group "
                    "WHERE group_name = 'credit.team_lead'",
                )
                is False
            )
            assert await column(c, _CODES_OF_ROLE, g="credit.team_lead") == []
    finally:
        # Leave the database as the other tests expect it: nobody holds the role, no row for it.
        async with engine.begin() as c:
            await c.execute(
                text(
                    "DELETE FROM onboard.user_group WHERE user_uid IN "
                    '(SELECT uid FROM onboard."user" WHERE email = :e)'
                ),
                {"e": email},
            )
            await c.execute(
                text(
                    "DELETE FROM onboard.user_tenant WHERE user_uid IN "
                    '(SELECT uid FROM onboard."user" WHERE email = :e)'
                ),
                {"e": email},
            )
            await c.execute(text('DELETE FROM onboard."user" WHERE email = :e'), {"e": email})
        alembic("downgrade", "MTIS_0001")
        alembic("upgrade", "head")


async def test_downgrading_ccd_0002_removes_only_the_two_case_action_codes(
    engine: AsyncEngine,
) -> None:
    """Back to CCD_0001: the codes and their mappings go, the roles keep everything else."""
    alembic("downgrade", "CCD_0001")
    try:
        async with engine.connect() as c:
            assert (
                await scalar(
                    c,
                    "SELECT count(*) FROM onboard.auth_permission "
                    "WHERE code IN ('case.release', 'case.pickup_handoff')",
                )
                == 0
            )
            assert set(await column(c, _CODES_OF_ROLE, g="sales.account_manager")) == {
                "queue.view_own"
            }
            assert set(await column(c, _CODES_OF_ROLE, g="mdm.specialist")) == {
                "queue.view_own",
                "signoff.business_unit",
            }
    finally:
        alembic("upgrade", "head")
