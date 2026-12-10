"""Migration 0011 seeds the permission matrix; at that revision the database holds what the matrix
module says. (Later migrations change that: ROLE_0001 empties every role, see test_role_0001.)"""

from __future__ import annotations

from collections.abc import AsyncIterator

import pytest_asyncio
from mckesson_db.permission_matrix import ACTIONS, ROLES
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine

from tests.helpers import alembic, column, scalar

_ADDED_AFTER_0011 = {
    "sales.account_manager",
    "customer_success.specialist",
    "technology.specialist",
}
# CCD_0002's two codes: they do not exist at 0011.
_CASE_ACTION_CODES = {"case.release", "case.pickup_handoff"}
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


async def test_every_permission_of_the_matrix_exists_and_is_active(
    at_0011: AsyncConnection,
) -> None:
    for code in set(ACTIONS) - _CASE_ACTION_CODES:
        assert await scalar(
            at_0011, "SELECT is_active FROM onboard.auth_permission WHERE code = :c", c=code
        ), code


async def test_every_role_carries_what_the_matrix_says(at_0011: AsyncConnection) -> None:
    for role, codes in ROLES.items():
        if role in _ADDED_AFTER_0011:
            continue  # ROLE_0001 created these; they do not exist at 0011
        codes = codes - _CASE_ACTION_CODES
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


async def test_ccd_0002_adds_the_two_case_action_codes_and_sales_may_release(
    conn: AsyncConnection,
) -> None:
    """At head: both codes exist, Sales holds case.release, and nobody holds case.pickup_handoff
    (the MDM Specialist gets it when the matrix is mapped again)."""
    for code in _CASE_ACTION_CODES:
        assert await scalar(
            conn, "SELECT is_active FROM onboard.auth_permission WHERE code = :c", c=code
        ), code
    assert "case.release" in set(await column(conn, _CODES_OF_ROLE, g="sales.account_manager"))
    assert (
        await scalar(
            conn,
            "SELECT count(*) FROM onboard.auth_group_permission gp "
            "JOIN onboard.auth_permission p ON p.uid = gp.permission_uid "
            "WHERE p.code = 'case.pickup_handoff'",
        )
        == 0
    )


async def test_downgrading_ccd_0002_removes_only_the_two_case_action_codes(
    engine: AsyncEngine,
) -> None:
    """Back to ROLE_0002: the codes and the mapping go, Sales keeps what ROLE_0002 gave it."""
    alembic("downgrade", "ROLE_0002")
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
            assert set(await column(c, _CODES_OF_ROLE, g="sales.account_manager")) == (
                ROLES["sales.account_manager"] - _CASE_ACTION_CODES
            )
    finally:
        alembic("upgrade", "head")
