# ruff: noqa: E501
"""WFE_0011: E01 gets ``check_start_event`` at position 1 and the case gets ``primary_user_uid``.

The rows move down by one (last first), the new row copies the approval of the row it sits before,
downgrade restores everything, the step can be repeated, a database with no E01 rows gets none, and
the check constraint and the column follow.
"""

from __future__ import annotations

import importlib
from typing import Any

import pytest
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncEngine
from testing.helpers import SYSTEM_USER, alembic, revision_before

EVENT = "salesforce.opportunity.secure_voc"
APPROVER = "00000000-0000-0000-0099-0000000000b1"
BEFORE = [
    (1, "create_tenant", True),
    (2, "create_onboarding", True),
    (13, "record_values", False),
    (14, "add_external_ref", False),
    (15, "create_user", False),
    (16, "record_identifier", False),
    (17, "create_account", False),
]
# What a database that ran WFR_0001 holds: the creation rows at 3 to 7, enabled
RELEASED = [
    (1, "create_tenant", True),
    (2, "create_onboarding", True),
    (3, "record_values", True),
    (4, "add_external_ref", True),
    (5, "create_user", True),
    (6, "record_identifier", True),
    (7, "create_account", True),
]
AFTER = [
    (1, "check_start_event", True),
    (2, "create_tenant", True),
    (3, "create_onboarding", True),
    *BEFORE[2:],
]
ROWS = (
    "SELECT a.position, a.action_type, a.enabled FROM config.event_prerequisite_action a "
    "JOIN config.event_definition d ON d.uid = a.event_definition_uid "
    "WHERE d.event_type = :e ORDER BY a.position"
)


async def rows(engine: AsyncEngine) -> list[tuple[Any, ...]]:
    async with engine.connect() as c:
        return [tuple(r) for r in (await c.execute(text(ROWS), {"e": EVENT})).all()]


async def seed_before(engine: AsyncEngine, layout: list[tuple[int, str, bool]] = BEFORE) -> None:
    async with engine.begin() as c:
        await c.execute(
            text(
                'INSERT INTO onboard."user" (uid, user_type, email, display_name, status, created_by, updated_by) '
                "VALUES (:a, 'internal', 'approver-0011@example.invalid', 'Approver', 'active', :s, :s)"
            ),
            {"a": APPROVER, "s": SYSTEM_USER},
        )
        await c.execute(
            text(
                "INSERT INTO config.event_definition (created_by, updated_by, event_type, "
                "source_system, correlation_path) VALUES (:s, :s, :e, 'salesforce', '$.x')"
            ),
            {"s": SYSTEM_USER, "e": EVENT},
        )
        for position, kind, enabled in layout:
            await c.execute(
                text(
                    "INSERT INTO config.event_prerequisite_action (created_by, updated_by, "
                    "event_definition_uid, position, action_type, enabled, status, approved_by, approved_at) "
                    "SELECT :s, :s, uid, :p, :k, :en, 'approved', :a, now() "
                    "FROM config.event_definition WHERE event_type = :e"
                ),
                {
                    "s": SYSTEM_USER,
                    "p": position,
                    "k": kind,
                    "en": enabled,
                    "e": EVENT,
                    "a": APPROVER,
                },
            )


async def wipe(engine: AsyncEngine) -> None:
    async with engine.begin() as c:
        await c.execute(
            text(
                "DELETE FROM config.event_prerequisite_action WHERE event_definition_uid IN "
                "(SELECT uid FROM config.event_definition WHERE event_type = :e)"
            ),
            {"e": EVENT},
        )
        await c.execute(
            text("DELETE FROM config.event_definition WHERE event_type = :e"), {"e": EVENT}
        )
        await c.execute(text('DELETE FROM onboard."user" WHERE uid = :a'), {"a": APPROVER})


async def column_exists(engine: AsyncEngine) -> bool:
    async with engine.connect() as c:
        return bool(
            (
                await c.execute(
                    text(
                        "SELECT count(*) FROM information_schema.columns WHERE table_schema = 'runtime' "
                        "AND table_name = 'onboarding_case' AND column_name = 'primary_user_uid'"
                    )
                )
            ).scalar_one()
        )


async def test_upgrade_adds_the_check_row_and_the_column_and_downgrade_restores_both(
    engine: AsyncEngine,
) -> None:
    alembic("downgrade", revision_before("WFE_0011"))
    await seed_before(engine)
    try:
        assert not await column_exists(engine)
        alembic("upgrade", "WFE_0011")
        assert await rows(engine) == AFTER
        assert await column_exists(engine)
        alembic("downgrade", revision_before("WFE_0011"))
        assert await rows(engine) == BEFORE
        assert not await column_exists(engine)
    finally:
        await wipe(engine)
        alembic("upgrade", "head")


async def test_a_released_database_gets_the_gate_and_its_old_creation_rows_are_parked_disabled(
    engine: AsyncEngine,
) -> None:
    """Dev and QA ran WFR_0001: E01 holds create_tenant 1, create_onboarding 2 and the creation rows
    3 to 7, enabled. They must not run beside S01's service calls."""
    alembic("downgrade", revision_before("WFE_0011"))
    await seed_before(engine, RELEASED)
    try:
        alembic("upgrade", "WFE_0011")
        assert await rows(engine) == AFTER
    finally:
        await wipe(engine)
        alembic("upgrade", "head")


async def test_the_new_row_is_approved_like_the_row_it_sits_before(engine: AsyncEngine) -> None:
    alembic("downgrade", revision_before("WFE_0011"))
    await seed_before(engine)
    try:
        alembic("upgrade", "WFE_0011")
        async with engine.connect() as c:
            got = (
                await c.execute(
                    text(
                        "SELECT a.status, a.approved_by::text, a.approved_at IS NOT NULL, a.params::text "
                        "FROM config.event_prerequisite_action a JOIN config.event_definition d "
                        "ON d.uid = a.event_definition_uid WHERE d.event_type = :e AND a.position = 1"
                    ),
                    {"e": EVENT},
                )
            ).one()
        assert tuple(got) == ("approved", APPROVER, True, "{}")
    finally:
        await wipe(engine)
        alembic("upgrade", "head")


async def test_the_step_can_be_repeated(engine: AsyncEngine) -> None:
    module = importlib.import_module("migrations.versions.WFE_0011_check_start_event")
    alembic("downgrade", revision_before("WFE_0011"))
    await seed_before(engine)
    try:
        alembic("upgrade", "WFE_0011")
        async with engine.begin() as c:
            for stmt in module.UPGRADE:
                await c.execute(text(stmt))
        assert await rows(engine) == AFTER
    finally:
        await wipe(engine)
        alembic("upgrade", "head")


async def test_a_database_with_no_start_event_rows_gets_none(engine: AsyncEngine) -> None:
    alembic("downgrade", revision_before("WFE_0011"))
    try:
        alembic("upgrade", "WFE_0011")
        assert await rows(engine) == []
    finally:
        alembic("upgrade", "head")


async def test_the_check_constraint_allows_the_new_type_only_after_the_upgrade(
    engine: AsyncEngine,
) -> None:
    flip = (
        "UPDATE config.event_prerequisite_action SET action_type = 'check_start_event' "
        "WHERE position = 17 AND event_definition_uid = "
        "(SELECT uid FROM config.event_definition WHERE event_type = :e)"
    )
    alembic("downgrade", revision_before("WFE_0011"))
    await seed_before(engine)
    try:
        with pytest.raises(IntegrityError):
            async with engine.begin() as c:
                await c.execute(text(flip), {"e": EVENT})
        alembic("upgrade", "WFE_0011")
        async with engine.begin() as c:
            await c.execute(text(flip), {"e": EVENT})
    finally:
        await wipe(engine)
        alembic("upgrade", "head")


async def test_the_indexes_the_primary_user_rule_relies_on_exist(engine: AsyncEngine) -> None:
    async with engine.connect() as c:
        found = {
            r[0]
            for r in (
                await c.execute(
                    text(
                        "SELECT indexname FROM pg_indexes WHERE indexname IN "
                        "('tenant_id_salesforce_account_uk', 'onboarding_case_tenant')"
                    )
                )
            ).all()
        }
    assert found == {"tenant_id_salesforce_account_uk", "onboarding_case_tenant"}


async def test_an_edited_row_in_the_way_stops_the_upgrade_instead_of_leaving_e01_without_its_gate(
    engine: AsyncEngine,
) -> None:
    alembic("downgrade", revision_before("WFE_0011"))
    await seed_before(engine)
    async with engine.begin() as c:  # an edited row left at position 3
        await c.execute(
            text(
                "INSERT INTO config.event_prerequisite_action (created_by, updated_by, "
                "event_definition_uid, position, action_type, enabled, status, approved_by, approved_at) "
                "SELECT :s, :s, uid, 3, 'record_decision', true, 'approved', :a, now() "
                "FROM config.event_definition WHERE event_type = :e"
            ),
            {"s": SYSTEM_USER, "e": EVENT, "a": APPROVER},
        )
    try:
        with pytest.raises(AssertionError, match="check_start_event"):
            alembic("upgrade", "WFE_0011")
    finally:
        await wipe(engine)
        alembic("upgrade", "head")
