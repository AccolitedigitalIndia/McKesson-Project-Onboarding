"""Migration VIS_0001: ``case.view_all_in_tenant`` goes only to a role that already holds a
permission, so no role gains a sign-in; the downgrade takes it back."""

from __future__ import annotations

from mckesson_db.permission_matrix import VIEW_ALL_IN_TENANT
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine
from testing.helpers import alembic, column, revision_before

_CODES_OF_ROLE = (
    "SELECT p.code FROM onboard.auth_permission p "
    "JOIN onboard.auth_group_permission gp ON gp.permission_uid = p.uid "
    "JOIN onboard.auth_group g ON g.uid = gp.group_uid WHERE g.group_name = :g ORDER BY p.code"
)
_CLEAR = (
    "DELETE FROM onboard.auth_group_permission WHERE group_uid IN "
    "(SELECT uid FROM onboard.auth_group "
    "WHERE group_name IN ('onboarding.team_lead', 'portal.admin'))"
)
_GIVE_QUEUE = (
    "INSERT INTO onboard.auth_group_permission (group_uid, permission_uid) "
    "SELECT g.uid, p.uid FROM onboard.auth_group g, onboard.auth_permission p "
    "WHERE g.group_name = :g AND p.code = 'queue.view_own' ON CONFLICT DO NOTHING"
)


async def test_the_code_goes_only_to_a_role_that_already_holds_something(
    engine: AsyncEngine,
) -> None:
    alembic("downgrade", revision_before("VIS_0001"))
    try:
        async with engine.begin() as c:
            await c.exec_driver_sql(_CLEAR)
            # the team lead holds a permission; the administrator holds nothing
            await c.execute(text(_GIVE_QUEUE), {"g": "onboarding.team_lead"})
        alembic("upgrade", "head")
        async with engine.connect() as c:
            lead = await column(c, _CODES_OF_ROLE, g="onboarding.team_lead")
            admin = await column(c, _CODES_OF_ROLE, g="portal.admin")
            specialist = await column(c, _CODES_OF_ROLE, g="onboarding.specialist")
        assert VIEW_ALL_IN_TENANT in lead and "queue.view_own" in lead
        assert admin == [], "a role that holds nothing gets no session: it must not gain one"
        assert VIEW_ALL_IN_TENANT not in specialist

        alembic("downgrade", revision_before("VIS_0001"))
        async with engine.connect() as c:
            assert VIEW_ALL_IN_TENANT not in await column(
                c, _CODES_OF_ROLE, g="onboarding.team_lead"
            )
            exists = await column(
                c, "SELECT code FROM onboard.auth_permission WHERE code = :c", c=VIEW_ALL_IN_TENANT
            )
            assert exists == [], "the code goes with the downgrade"
    finally:
        async with engine.begin() as c:
            await c.exec_driver_sql(_CLEAR)
        alembic("upgrade", "head")
