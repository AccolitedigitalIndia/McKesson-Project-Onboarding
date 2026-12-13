"""Migration ROLE_0003: the customer roles hold access.send_invitation (was wizard.access)."""

from __future__ import annotations

from mckesson_db.permission_matrix import ROLES
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine
from testing.helpers import alembic, column, scalar

CUSTOMER = ("primary", "secondary")
STAFF = ("sales.account_manager", "customer_success.specialist", "technology.specialist")
_CODES_OF_ROLE = (
    "SELECT p.code FROM onboard.auth_permission p "
    "JOIN onboard.auth_group_permission gp ON gp.permission_uid = p.uid "
    "JOIN onboard.auth_group g ON g.uid = gp.group_uid WHERE g.group_name = :g"
)


async def test_the_customer_roles_hold_what_the_matrix_says(conn: AsyncConnection) -> None:
    for role in CUSTOMER:
        assert (
            set(await column(conn, _CODES_OF_ROLE, g=role))
            == ROLES[role]
            == {"access.send_invitation"}
        )


async def test_the_permission_is_renamed_not_duplicated(conn: AsyncConnection) -> None:
    codes = await column(
        conn,
        "SELECT code FROM onboard.auth_permission WHERE code IN "
        "('wizard.access', 'access.send_invitation')",
    )
    assert codes == ["access.send_invitation"]


async def test_no_other_role_holds_a_permission(conn: AsyncConnection) -> None:
    """The three staff roles of ROLE_0002 hold nothing any more: only the customer roles do."""
    others = await scalar(
        conn,
        "SELECT count(*) FROM onboard.auth_group_permission gp JOIN onboard.auth_group g "
        "ON g.uid = gp.group_uid WHERE g.group_name <> ALL(:customer)",
        customer=list(CUSTOMER),
    )
    assert others == 0


async def test_downgrading_gives_the_staff_roles_their_set_back_and_upgrading_takes_it_away(
    engine: AsyncEngine,
) -> None:
    try:
        alembic("downgrade", "ROLE_0002")
        async with engine.connect() as c:
            # the permission has its old name back, held by no one
            assert await column(
                c,
                "SELECT code FROM onboard.auth_permission WHERE code IN "
                "('wizard.access', 'access.send_invitation')",
            ) == ["wizard.access"]
            for role in CUSTOMER:
                assert await column(c, _CODES_OF_ROLE, g=role) == []
            for role in STAFF:
                assert set(await column(c, _CODES_OF_ROLE, g=role)) == ROLES[role], role
    finally:
        alembic("upgrade", "head")
    async with engine.connect() as c:
        for role in CUSTOMER:
            assert set(await column(c, _CODES_OF_ROLE, g=role)) == ROLES[role]
        for role in STAFF:
            assert await column(c, _CODES_OF_ROLE, g=role) == [], role


async def test_a_mapping_added_since_is_not_touched(engine: AsyncEngine) -> None:
    """Only ROLE_0002's own mappings are taken back, not any other mapping on those roles."""
    try:
        alembic("downgrade", "ROLE_0002")
        async with engine.begin() as c:
            await c.execute(
                text(
                    "INSERT INTO onboard.auth_group_permission (group_uid, permission_uid) "
                    "SELECT g.uid, p.uid FROM onboard.auth_group g, onboard.auth_permission p "
                    "WHERE g.group_name = 'sales.account_manager' AND p.code = 'roles.manage'"
                )
            )
    finally:
        alembic("upgrade", "head")
    async with engine.begin() as c:
        try:
            assert await column(c, _CODES_OF_ROLE, g="sales.account_manager") == ["roles.manage"]
        finally:  # the database is shared: leave nothing behind
            await c.execute(
                text(
                    "DELETE FROM onboard.auth_group_permission WHERE group_uid IN "
                    "(SELECT uid FROM onboard.auth_group "
                    "WHERE group_name = 'sales.account_manager')"
                )
            )
