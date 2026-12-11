"""Migration ROLE_0003: the customer roles hold wizard.access again."""

from __future__ import annotations

from mckesson_db.permission_matrix import ROLES
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine

from tests.helpers import alembic, column, scalar

CUSTOMER = ("primary", "secondary")
_CODES_OF_ROLE = (
    "SELECT p.code FROM onboard.auth_permission p "
    "JOIN onboard.auth_group_permission gp ON gp.permission_uid = p.uid "
    "JOIN onboard.auth_group g ON g.uid = gp.group_uid WHERE g.group_name = :g"
)


async def test_the_customer_roles_hold_what_the_matrix_says(conn: AsyncConnection) -> None:
    for role in CUSTOMER:
        assert set(await column(conn, _CODES_OF_ROLE, g=role)) == ROLES[role] == {"wizard.access"}


async def test_downgrading_removes_exactly_those_mappings_and_upgrading_restores_them(
    engine: AsyncEngine,
) -> None:
    try:
        alembic("downgrade", "ROLE_0002")
        async with engine.connect() as c:
            for role in CUSTOMER:
                assert await column(c, _CODES_OF_ROLE, g=role) == []
            # the three roles of ROLE_0002 keep theirs
            assert await scalar(c, "SELECT count(*) FROM onboard.auth_group_permission") != 0
    finally:
        alembic("upgrade", "head")
    async with engine.connect() as c:
        for role in CUSTOMER:
            assert set(await column(c, _CODES_OF_ROLE, g=role)) == ROLES[role]
