# ruff: noqa: E501
"""WFE_0010: the start event stops creating the onboarding's records itself (MPL-1061).

The five creations are disabled and moved to positions 13 to 17; downgrade puts them back; the step
can be repeated; a copy a later release inserts at the old position is removed; a row a person
edited is left alone.
"""

from __future__ import annotations

import importlib
from typing import Any

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine
from testing.helpers import SYSTEM_USER, alembic, revision_before

EVENT = "salesforce.opportunity.secure_voc"
OLD = [
    (1, "create_tenant"),
    (2, "create_onboarding"),
    (3, "record_values"),
    (4, "add_external_ref"),
    (5, "create_user"),
    (6, "record_identifier"),
    (7, "create_account"),
]
ROWS = (
    "SELECT a.position, a.action_type, a.enabled FROM config.event_prerequisite_action a "
    "JOIN config.event_definition d ON d.uid = a.event_definition_uid "
    "WHERE d.event_type = :e ORDER BY a.position"
)


async def rows(engine: AsyncEngine) -> list[tuple[Any, ...]]:
    async with engine.connect() as c:
        return [tuple(r) for r in (await c.execute(text(ROWS), {"e": EVENT})).all()]


async def seed_old_state(engine: AsyncEngine) -> None:
    async with engine.begin() as c:
        await c.execute(
            text(
                "INSERT INTO config.event_definition (created_by, updated_by, event_type, "
                "source_system, correlation_path) VALUES (:s, :s, :e, 'salesforce', '$.x')"
            ),
            {"s": SYSTEM_USER, "e": EVENT},
        )
        for position, kind in OLD:
            await c.execute(
                text(
                    "INSERT INTO config.event_prerequisite_action (created_by, updated_by, "
                    "event_definition_uid, position, action_type) SELECT :s, :s, uid, :p, :k "
                    "FROM config.event_definition WHERE event_type = :e"
                ),
                {"s": SYSTEM_USER, "p": position, "k": kind, "e": EVENT},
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


NEW = [
    (1, "create_tenant", True),
    (2, "create_onboarding", True),
    (13, "record_values", False),
    (14, "add_external_ref", False),
    (15, "create_user", False),
    (16, "record_identifier", False),
    (17, "create_account", False),
]


async def test_the_five_creations_are_disabled_and_moved_and_downgrade_restores_them(
    engine: AsyncEngine,
) -> None:
    alembic("downgrade", revision_before("WFE_0010"))
    await seed_old_state(engine)
    try:
        alembic("upgrade", "WFE_0010")
        assert await rows(engine) == NEW
        alembic("downgrade", revision_before("WFE_0010"))
        assert await rows(engine) == [(p, k, True) for p, k in OLD]
    finally:
        await wipe(engine)
        alembic("upgrade", "head")


async def test_the_step_can_be_repeated(engine: AsyncEngine) -> None:
    module = importlib.import_module("migrations.versions.WFE_0010_cut_over_e01")
    alembic("downgrade", revision_before("WFE_0010"))
    await seed_old_state(engine)
    try:
        alembic("upgrade", "WFE_0010")
        async with engine.begin() as c:
            for stmt in module.UPGRADE:
                await c.execute(text(stmt))
        assert await rows(engine) == NEW
    finally:
        await wipe(engine)
        alembic("upgrade", "head")


async def test_a_copy_loaded_again_at_the_old_position_is_removed(engine: AsyncEngine) -> None:
    module = importlib.import_module("migrations.versions.WFE_0010_cut_over_e01")
    alembic("downgrade", revision_before("WFE_0010"))
    await seed_old_state(engine)
    try:
        alembic("upgrade", "WFE_0010")
        async with engine.begin() as c:  # a release loaded again: the old rows at 3 to 7
            for position, kind in OLD[2:]:
                await c.execute(
                    text(
                        "INSERT INTO config.event_prerequisite_action (created_by, updated_by, "
                        "event_definition_uid, position, action_type) SELECT :s, :s, uid, :p, :k "
                        "FROM config.event_definition WHERE event_type = :e"
                    ),
                    {"s": SYSTEM_USER, "p": position, "k": kind, "e": EVENT},
                )
            for stmt in module.UPGRADE:
                await c.execute(text(stmt))
        assert await rows(engine) == NEW
    finally:
        await wipe(engine)
        alembic("upgrade", "head")


async def test_a_row_a_person_edited_is_left_alone(engine: AsyncEngine) -> None:
    alembic("downgrade", revision_before("WFE_0010"))
    await seed_old_state(engine)
    async with engine.begin() as c:
        await c.execute(
            text(
                'INSERT INTO onboard."user" (uid, user_type, email, display_name, status, created_by, updated_by) '
                "VALUES ('00000000-0000-0000-0099-000000000001', 'internal', 'editor@example.invalid', 'Editor', 'active', :s, :s)"
            ),
            {"s": SYSTEM_USER},
        )
        await c.execute(
            text(
                "UPDATE config.event_prerequisite_action SET updated_by = '00000000-0000-0000-0099-000000000001' "
                "WHERE action_type = 'create_user'"
            )
        )
    try:
        alembic("upgrade", "WFE_0010")
        found = await rows(engine)
        assert (5, "create_user", True) in found
        assert (15, "create_user", False) not in found
    finally:
        async with engine.begin() as c:
            await c.execute(
                text("UPDATE config.event_prerequisite_action SET updated_by = :s"),
                {"s": SYSTEM_USER},
            )
        await wipe(engine)
        async with engine.begin() as c:
            await c.execute(
                text(
                    "DELETE FROM onboard.\"user\" WHERE uid = '00000000-0000-0000-0099-000000000001'"
                )
            )
        alembic("upgrade", "head")
