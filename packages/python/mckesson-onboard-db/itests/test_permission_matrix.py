"""Migration 0011 seeds the permission matrix; at that revision the database holds what the matrix
module says. (Later migrations change that: ROLE_0001 empties every role, see test_role_0001.)"""

from __future__ import annotations

from collections.abc import AsyncIterator

import pytest_asyncio
from mckesson_db.permission_matrix import ACTIONS, ROLES
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine
from testing.helpers import alembic, column, revision_before, scalar

_ADDED_AFTER_0011 = {
    "bd.sales_ae",
    "customer_success.specialist",
    "technology.specialist",
}
# CCD_0002's code: it does not exist at 0011.
_CASE_ACTION_CODES = {"case.release"}
# PERM_0001's codes that PERM_0002 maps to the Team Lead: they do not exist at 0011 either.
_PERM_0002_CODES = {"case.hold", "case.cancel"}
# (PERM_0003's codes are 0011's own: they exist at 0011 and the Team Lead holds them there.)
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


async def test_every_permission_of_the_matrix_exists_and_is_active(
    at_0011: AsyncConnection,
) -> None:
    for code in set(ACTIONS) - _NOT_AT_0011:
        name = _AT_0011.get(code, code)
        assert await scalar(
            at_0011, "SELECT is_active FROM onboard.auth_permission WHERE code = :c", c=name
        ), name


async def test_every_role_carries_what_the_matrix_says(at_0011: AsyncConnection) -> None:
    for role, matrix_codes in ROLES.items():
        codes = {_AT_0011.get(c, c) for c in matrix_codes}
        if role in _ADDED_AFTER_0011:
            continue  # ROLE_0001 created these; they do not exist at 0011
        codes = codes - _NOT_AT_0011
        held = set(await column(at_0011, _CODES_OF_ROLE, g=role))
        # portal.admin also keeps what 0008 gave it, so it may hold more than the matrix adds.
        assert codes <= held, f"{role} is missing {sorted(codes - held)}"
        if role != "portal.admin":
            assert held == codes, f"{role} holds more than the matrix says"


async def test_portal_admin_keeps_what_migration_0008_gave_it(at_0011: AsyncConnection) -> None:
    held = set(await column(at_0011, _CODES_OF_ROLE, g="portal.admin"))
    assert {"onboarding.view", "onboarding.review", "rules.edit", "roles.manage"} <= held


async def test_roles_left_out_of_the_document_do_not_exist_yet(at_0011: AsyncConnection) -> None:
    """Regulatory and the MDM / GPO Team Leads are not in the grid: not invented, so absent."""
    for role in ("regulatory.specialist", "regulatory.team_lead", "mdm.team_lead", "gpo.team_lead"):
        assert (
            await scalar(
                at_0011, "SELECT count(*) FROM onboard.auth_group WHERE group_name = :g", g=role
            )
            == 0
        ), role


async def test_downgrading_0011_removes_what_it_added_and_keeps_0008s_roles(
    engine: AsyncEngine,
) -> None:
    # Start from 0008's seed: ROLE_0001 emptied the mappings 0008 made, and a downgrade cannot
    # bring them back.
    try:
        alembic("downgrade", "0007")
        alembic("upgrade", "0011")
        alembic("downgrade", "0010")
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
    try:
        alembic("downgrade", "0007")
        alembic("upgrade", "0011")
        async with engine.connect() as c:
            before = await scalar(c, "SELECT count(*) FROM onboard.auth_group_permission")
        alembic("downgrade", "0010")
        alembic("upgrade", "0011")
        async with engine.connect() as c:
            assert await scalar(c, "SELECT count(*) FROM onboard.auth_group_permission") == before
    finally:
        alembic("upgrade", "head")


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


async def test_downgrading_ccd_0002_removes_only_the_release_code(
    engine: AsyncEngine,
) -> None:
    """Back to before CCD_0002: the code and its mapping go, and Sales holds nothing again
    (ROLE_0003 took back what ROLE_0002 gave it)."""
    alembic("downgrade", revision_before("CCD_0002"))
    try:
        async with engine.connect() as c:
            assert (
                await scalar(
                    c,
                    "SELECT count(*) FROM onboard.auth_permission WHERE code = 'case.release'",
                )
                == 0
            )
            # Below ROLE_0004 the role still has its old name.
            assert await column(c, _CODES_OF_ROLE, g="sales.account_manager") == []
    finally:
        alembic("upgrade", "head")
