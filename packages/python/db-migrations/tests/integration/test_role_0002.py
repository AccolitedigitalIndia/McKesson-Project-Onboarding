"""Migration ROLE_0002: the three roles ROLE_0001 created hold the former credit.team_lead set."""

from __future__ import annotations

from mckesson_db.permission_matrix import ROLES
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine

from tests.helpers import alembic, column, scalar

THREE = ("sales.account_manager", "customer_success.specialist", "technology.specialist")
_CODES_OF_ROLE = (
    "SELECT p.code FROM onboard.auth_permission p "
    "JOIN onboard.auth_group_permission gp ON gp.permission_uid = p.uid "
    "JOIN onboard.auth_group g ON g.uid = gp.group_uid WHERE g.group_name = :g"
)


async def test_the_three_roles_hold_what_the_matrix_says(conn: AsyncConnection) -> None:
    for role in THREE:
        assert set(await column(conn, _CODES_OF_ROLE, g=role)) == ROLES[role], role


async def test_no_other_role_holds_a_permission(conn: AsyncConnection) -> None:
    others = await scalar(
        conn,
        "SELECT count(*) FROM onboard.auth_group_permission gp JOIN onboard.auth_group g "
        "ON g.uid = gp.group_uid WHERE g.group_name <> ALL(:three)",
        three=list(THREE),
    )
    assert others == 0


async def test_downgrading_removes_exactly_those_mappings_and_upgrading_restores_them(
    engine: AsyncEngine,
) -> None:
    try:
        alembic("downgrade", "ROLE_0001")
        async with engine.connect() as c:
            assert await scalar(c, "SELECT count(*) FROM onboard.auth_group_permission") == 0
    finally:
        alembic("upgrade", "head")
    async with engine.connect() as c:
        for role in THREE:
            assert set(await column(c, _CODES_OF_ROLE, g=role)) == ROLES[role], role
