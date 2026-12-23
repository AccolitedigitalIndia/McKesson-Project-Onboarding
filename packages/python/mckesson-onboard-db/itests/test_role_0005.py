"""Migration ROLE_0005: the onboarding roles and the credit team lead get the mappings of the
Release 1 permissions sheet that no earlier migration made."""

# These tests downgrade and upgrade the shared test database (and restore head afterwards), so they
# need a throwaway database and a serial run; do not run them in parallel.

from __future__ import annotations

from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine
from testing.helpers import alembic, column, revision_before

_ONBOARDING_SPECIALIST = {
    "queue.view_own",
    "document.review",
    "envelope.void_request",
    "invitation.resend",
}
_ONBOARDING_TEAM_LEAD = _ONBOARDING_SPECIALIST | {
    "queue.view_team",
    "task.reassign",
    "envelope.void_approve",
    "validation.override",
    "case.view_cross_team",
    "case.view_all_in_tenant",  # VIS_0001 only maps it to a role that held something
}
_TASK_0001_TEAM_LEAD = {
    "queue.view_own",
    "queue.view_team",
    "task.reassign",
    "signoff.business_unit",
}
_CREDIT_TEAM_LEAD = _TASK_0001_TEAM_LEAD | {"validation.override", "case.view_cross_team"}
_CODES_OF_ROLE = (
    "SELECT p.code FROM onboard.auth_permission p "
    "JOIN onboard.auth_group_permission gp ON gp.permission_uid = p.uid "
    "JOIN onboard.auth_group g ON g.uid = gp.group_uid WHERE g.group_name = :g"
)


async def test_the_roles_hold_the_sheet_mappings(conn: AsyncConnection) -> None:
    held = {
        role: set(await column(conn, _CODES_OF_ROLE, g=role))
        for role in ("onboarding.specialist", "onboarding.team_lead", "credit.team_lead")
    }
    assert held == {
        "onboarding.specialist": _ONBOARDING_SPECIALIST,
        # at head PERM_0002 has also given the team lead case.hold and case.cancel
        "onboarding.team_lead": _ONBOARDING_TEAM_LEAD | {"case.hold", "case.cancel"},
        "credit.team_lead": _CREDIT_TEAM_LEAD,
    }


async def test_roles_the_migration_leaves_alone_keep_what_they_held(conn: AsyncConnection) -> None:
    # the specialists hold what TASK_0001 gave them (no document.review), Sales what SALES_0001 did
    assert set(await column(conn, _CODES_OF_ROLE, g="credit.specialist")) == {
        "queue.view_own",
        "signoff.business_unit",
    }
    assert set(await column(conn, _CODES_OF_ROLE, g="gpo.specialist")) == {
        "queue.view_own",
        "signoff.business_unit",
    }
    assert "document.review" not in await column(conn, _CODES_OF_ROLE, g="bd.sales_ae")


async def test_downgrading_removes_only_what_the_migration_added(engine: AsyncEngine) -> None:
    try:
        alembic("downgrade", revision_before("ROLE_0005"))
        async with engine.connect() as c:
            assert await column(c, _CODES_OF_ROLE, g="onboarding.specialist") == []
            assert await column(c, _CODES_OF_ROLE, g="onboarding.team_lead") == []
            assert set(await column(c, _CODES_OF_ROLE, g="credit.team_lead")) == (
                _TASK_0001_TEAM_LEAD
            )
    finally:
        alembic("upgrade", "head")
