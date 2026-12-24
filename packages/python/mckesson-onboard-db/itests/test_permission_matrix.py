"""Migration 0011 seeds the permission matrix; at that revision the database holds what the matrix
module says. (Later migrations change that: ROLE_0001 empties every role, see test_role_0001.)"""

from __future__ import annotations

from collections.abc import AsyncIterator

import pytest_asyncio
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine
from testing.helpers import alembic, column, scalar

_ADDED_AFTER_0011 = {
    "bd.sales_ae",
    "customer_success.specialist",
    "technology.specialist",
}
# CCD_0002's code: it does not exist at 0011.
_CASE_ACTION_CODES = {"case.release"}
# PERM_0001's codes that PERM_0002 maps to the Team Lead: they do not exist at 0011 either.
_PERM_0002_CODES = {"case.hold", "case.cancel"}
_NOT_AT_0011 = _CASE_ACTION_CODES | _PERM_0002_CODES
_CODES_OF_ROLE = (
    "SELECT p.code FROM onboard.auth_permission p "
    "JOIN onboard.auth_group_permission gp ON gp.permission_uid = p.uid "
    "JOIN onboard.auth_group g ON g.uid = gp.group_uid WHERE g.group_name = :g"
)


@pytest_asyncio.fixture
async def at_0011(engine: AsyncEngine) -> AsyncIterator[AsyncConnection]:
    """The database as migration 0011 leaves it (built from 0007 so 0008's seed is fresh), put
    back to head afterwards."""
    alembic("downgrade", "0007")
    alembic("upgrade", "0011")
    try:
        async with engine.connect() as c:
            yield c
    finally:
        alembic("upgrade", "head")


# ROLE_0003 renames the customer permission that 0011 seeded as wizard.access.
_AT_0011 = {"access.send_invitation": "wizard.access"}


async def test_ccd_0002_adds_the_release_code_and_sales_may_release(
    conn: AsyncConnection,
) -> None:
    """At head: the code exists and Sales holds case.release. There is no pick-up code: the
    workflow assigns MDM work automatically."""
    for code in _CASE_ACTION_CODES:
        assert await scalar(
            conn, "SELECT is_active FROM onboard.auth_permission WHERE code = :c", c=code
        ), code
    assert "case.release" in set(await column(conn, _CODES_OF_ROLE, g="bd.sales_ae"))
    assert not await scalar(
        conn, "SELECT count(*) FROM onboard.auth_permission WHERE code = 'case.pickup_handoff'"
    )


