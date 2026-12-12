# ruff: noqa: E501
"""Migrations WFE_0004 to WFE_0008: each one goes back and forth, and WFE_0004 refuses to go back
when what was made after it cannot be held by the old schema.

Each test downgrades to the revision BEFORE the migration (``revision_before``, so no revision is
named twice), looks at what the old schema holds, and upgrades to head again in a ``finally``.
"""

from __future__ import annotations

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine
from testing.helpers import SYSTEM_USER, alembic, column, revision_before, scalar

CONSTRAINT = (
    "SELECT pg_get_constraintdef(c.oid) FROM pg_constraint c "
    "WHERE c.conname = :n AND c.connamespace = CAST(:s AS regnamespace)"
)
HAS_COLUMN = (
    "SELECT count(*) FROM information_schema.columns "
    "WHERE table_schema = :s AND table_name = :t AND column_name = :c"
)
HAS_TABLE = (
    "SELECT count(*) FROM information_schema.tables WHERE table_schema = :s AND table_name = :t"
)


async def test_wfe_0008_adds_failed_events_and_downgrade_puts_them_back_to_scheduled(
    engine: AsyncEngine,
) -> None:
    async with engine.connect() as c:
        assert "'failed'" in str(
            await scalar(c, CONSTRAINT, n="scheduled_event_status_ck", s="runtime")
        )
        assert (
            await scalar(c, HAS_COLUMN, s="runtime", t="scheduled_event", c="failure_reason") == 1
        )
    try:
        alembic("downgrade", revision_before("WFE_0008"))
        async with engine.connect() as c:
            assert "'failed'" not in str(
                await scalar(c, CONSTRAINT, n="scheduled_event_status_ck", s="runtime")
            )
            assert (
                await scalar(c, HAS_COLUMN, s="runtime", t="scheduled_event", c="failure_reason")
                == 0
            )
    finally:
        alembic("upgrade", "head")
    async with engine.connect() as c:
        assert (
            await scalar(c, HAS_COLUMN, s="runtime", t="scheduled_event", c="failure_reason") == 1
        )


async def test_a_failed_event_needs_its_reason_and_only_a_failed_one_has_it(
    engine: AsyncEngine,
) -> None:
    async with engine.connect() as c:
        definition = str(await scalar(c, CONSTRAINT, n="scheduled_event_failure_ck", s="runtime"))
    assert "failed" in definition and "failure_reason" in definition


async def test_wfe_0007_adds_the_case_owner_and_the_assign_owner_action(
    engine: AsyncEngine,
) -> None:
    async with engine.connect() as c:
        assert (
            await scalar(c, HAS_COLUMN, s="runtime", t="onboarding_case", c="owner_user_uid") == 1
        )
        assert "assign_owner" in str(
            await scalar(c, CONSTRAINT, n="event_prerequisite_action_action_type_ck", s="config")
        )
    try:
        alembic("downgrade", revision_before("WFE_0007"))
        async with engine.connect() as c:
            assert (
                await scalar(c, HAS_COLUMN, s="runtime", t="onboarding_case", c="owner_user_uid")
                == 0
            )
            assert "assign_owner" not in str(
                await scalar(
                    c, CONSTRAINT, n="event_prerequisite_action_action_type_ck", s="config"
                )
            )
    finally:
        alembic("upgrade", "head")
    async with engine.connect() as c:
        assert (
            await scalar(c, HAS_COLUMN, s="runtime", t="onboarding_case", c="owner_user_uid") == 1
        )


async def test_the_owner_of_a_case_must_be_a_user(engine: AsyncEngine) -> None:
    """The column is a foreign key to onboard.user. That it is an INTERNAL user is enforced where
    the owner is assigned (``assign_owner`` in the worker, with its own test): the database holds
    the reference only."""
    async with engine.connect() as c:
        definition = str(
            await scalar(c, CONSTRAINT, n="onboarding_case_owner_user_uid_fk", s="runtime")
        )
    assert 'REFERENCES onboard."user"(uid)' in definition


async def test_wfe_0006_allows_cancelled_events_and_actions_and_downgrade_removes_them(
    engine: AsyncEngine,
) -> None:
    async with engine.connect() as c:
        assert "cancelled" in str(
            await scalar(c, CONSTRAINT, n="scheduled_event_status_ck", s="runtime")
        )
        assert "cancelled" in str(
            await scalar(c, CONSTRAINT, n="outbox_action_status_ck", s="runtime")
        )
    try:
        alembic("downgrade", revision_before("WFE_0006"))
        async with engine.connect() as c:
            assert "cancelled" not in str(
                await scalar(c, CONSTRAINT, n="scheduled_event_status_ck", s="runtime")
            )
            assert "cancelled" not in str(
                await scalar(c, CONSTRAINT, n="outbox_action_status_ck", s="runtime")
            )
    finally:
        alembic("upgrade", "head")
    async with engine.connect() as c:
        assert "cancelled" in str(
            await scalar(c, CONSTRAINT, n="outbox_action_status_ck", s="runtime")
        )


async def test_wfe_0005_adds_the_milestone_tables_and_downgrade_drops_them(
    engine: AsyncEngine,
) -> None:
    tables = column
    async with engine.connect() as c:
        added = [
            r
            for r in await tables(
                c,
                "SELECT table_name FROM information_schema.tables "
                "WHERE table_schema = 'config' AND table_name = 'milestone'",
            )
        ]
    assert added, "WFE_0005 is the handoff milestones"
    try:
        alembic("downgrade", revision_before("WFE_0005"))
        async with engine.connect() as c:
            left = await tables(
                c,
                "SELECT table_name FROM information_schema.tables "
                "WHERE table_schema = 'config' AND table_name = 'milestone'",
            )
        assert left == []
    finally:
        alembic("upgrade", "head")
    async with engine.connect() as c:
        again = await tables(
            c,
            "SELECT table_name FROM information_schema.tables "
            "WHERE table_schema = 'config' AND table_name = 'milestone'",
        )
    assert sorted(str(x) for x in again) == sorted(str(x) for x in added)


async def test_wfe_0004_retires_the_queue_and_downgrade_brings_it_back(
    engine: AsyncEngine,
) -> None:
    async with engine.connect() as c:
        assert await scalar(c, HAS_COLUMN, s="runtime", t="task", c="for_role") == 1
        assert await scalar(c, HAS_TABLE, s="config", t="escalation_mapping") == 0
    try:
        alembic("downgrade", revision_before("WFE_0004"))
        async with engine.connect() as c:
            assert await scalar(c, HAS_TABLE, s="config", t="escalation_mapping") == 1
            assert (
                await scalar(c, HAS_COLUMN, s="runtime", t="change_request", c="assigned_queue_uid")
                == 1
            )
            assert (
                await scalar(
                    c,
                    "SELECT is_nullable FROM information_schema.columns "
                    "WHERE table_schema = 'runtime' AND table_name = 'task' AND column_name = 'queue_uid'",
                )
                == "NO"
            )
    finally:
        alembic("upgrade", "head")
    async with engine.connect() as c:
        assert await scalar(c, HAS_TABLE, s="config", t="escalation_mapping") == 0


async def test_wfe_0004_refuses_to_go_back_while_an_action_has_no_queue(
    engine: AsyncEngine,
) -> None:
    """A ``create_task`` action made after WFE_0004 has a role and no queue: the old schema cannot
    hold it, so the downgrade stops, with nothing changed, rather than lose or invent a queue."""
    async with engine.begin() as c:
        await c.execute(
            text(
                "INSERT INTO config.workflow (uid, created_by, updated_by, workflow_key, name, config_scope) "
                "VALUES ('00000000-0000-0000-0aaa-000000000001', :s, :s, 'guard_test', 'Guard test', 'provider')"
            ),
            {"s": SYSTEM_USER},
        )
        await c.execute(
            text(
                "INSERT INTO config.workflow_version (uid, created_by, updated_by, workflow_uid, version_no) "
                "VALUES ('00000000-0000-0000-0aaa-000000000002', :s, :s, '00000000-0000-0000-0aaa-000000000001', 1)"
            ),
            {"s": SYSTEM_USER},
        )
        await c.execute(
            text(
                "INSERT INTO config.workflow_step (uid, created_by, updated_by, workflow_version_uid, step_key, code, name, scope, who, done_when) "
                "VALUES ('00000000-0000-0000-0aaa-000000000003', :s, :s, '00000000-0000-0000-0aaa-000000000002', 'guard', 'S01', 'Guard', 'onboarding', '{system}', '{}')"
            ),
            {"s": SYSTEM_USER},
        )
        await c.execute(
            text(
                "INSERT INTO config.workflow_step_action (created_by, updated_by, workflow_step_uid, action_type, params) "
                "VALUES (:s, :s, '00000000-0000-0000-0aaa-000000000003', 'create_task', "
                '\'{"role": "onboarding.specialist", "user_type": "internal"}\')'
            ),
            {"s": SYSTEM_USER},
        )
    try:
        with pytest.raises(AssertionError, match="Cannot downgrade WFE_0004"):
            alembic("downgrade", revision_before("WFE_0004"))
        async with engine.connect() as c:
            # nothing was changed by the refused downgrade
            assert await scalar(c, HAS_COLUMN, s="runtime", t="task", c="for_role") == 1
    finally:
        async with engine.begin() as c:
            for table, key in (
                (
                    "config.workflow_step_action",
                    "workflow_step_uid = '00000000-0000-0000-0aaa-000000000003'",
                ),
                ("config.workflow_step", "uid = '00000000-0000-0000-0aaa-000000000003'"),
                ("config.workflow_version", "uid = '00000000-0000-0000-0aaa-000000000002'"),
                ("config.workflow", "uid = '00000000-0000-0000-0aaa-000000000001'"),
            ):
                await c.execute(text(f"DELETE FROM {table} WHERE {key}"))
        alembic("upgrade", "head")


async def test_wfe_0004_gives_an_action_its_role_user_type_and_priority_from_its_queue(
    engine: AsyncEngine,
) -> None:
    """Backfill: an action made before WFE_0004 had only a queue. Going up, it gets ``role`` (the
    queue key), ``user_type`` (external for the two customer queues) and ``priority``; what it
    already said is kept."""
    ids = {
        "workflow": "00000000-0000-0000-0bbb-000000000001",
        "version": "00000000-0000-0000-0bbb-000000000002",
        "step": "00000000-0000-0000-0bbb-000000000003",
        "internal": "00000000-0000-0000-0bbb-000000000004",
        "external": "00000000-0000-0000-0bbb-000000000005",
        "a_internal": "00000000-0000-0000-0bbb-000000000006",
        "a_external": "00000000-0000-0000-0bbb-000000000007",
        "a_kept": "00000000-0000-0000-0bbb-000000000008",
    }
    alembic("downgrade", revision_before("WFE_0004"))
    try:
        async with engine.begin() as c:
            for uid, key, weight in (
                (ids["internal"], "backfill_internal", 7),
                (ids["external"], "customer_tasks", 3),
            ):
                await c.execute(
                    text(
                        "INSERT INTO config.queue (uid, created_by, updated_by, queue_key, name, priority_weight, roles) "
                        "VALUES (:u, :s, :s, :k, :k, :w, ARRAY['x']) ON CONFLICT (queue_key) DO NOTHING"
                    ),
                    {"u": uid, "s": SYSTEM_USER, "k": key, "w": weight},
                )
            queue = {
                key: (
                    await c.execute(
                        text("SELECT uid, priority_weight FROM config.queue WHERE queue_key = :k"),
                        {"k": key},
                    )
                ).one()
                for key in ("backfill_internal", "customer_tasks")
            }
            await c.execute(
                text(
                    "INSERT INTO config.workflow (uid, created_by, updated_by, workflow_key, name, config_scope) "
                    "VALUES (:w, :s, :s, 'backfill_test', 'Backfill test', 'provider')"
                ),
                {"w": ids["workflow"], "s": SYSTEM_USER},
            )
            await c.execute(
                text(
                    "INSERT INTO config.workflow_version (uid, created_by, updated_by, workflow_uid, version_no) "
                    "VALUES (:v, :s, :s, :w, 1)"
                ),
                {"v": ids["version"], "w": ids["workflow"], "s": SYSTEM_USER},
            )
            await c.execute(
                text(
                    "INSERT INTO config.workflow_step (uid, created_by, updated_by, workflow_version_uid, step_key, code, name, scope, who, done_when) "
                    "VALUES (:t, :s, :s, :v, 'backfill', 'S01', 'Backfill', 'onboarding', '{system}', '{}')"
                ),
                {"t": ids["step"], "v": ids["version"], "s": SYSTEM_USER},
            )
            for action, queue_key, params in (
                (ids["a_internal"], "backfill_internal", "{}"),
                (ids["a_external"], "customer_tasks", "{}"),
                (ids["a_kept"], "backfill_internal", '{"role": "kept.role", "priority": 99}'),
            ):
                await c.execute(
                    text(
                        "INSERT INTO config.workflow_step_action (uid, created_by, updated_by, workflow_step_uid, action_type, queue_uid, params) "
                        "VALUES (:a, :s, :s, :t, 'create_task', :q, CAST(:p AS jsonb))"
                    ),
                    {
                        "a": action,
                        "s": SYSTEM_USER,
                        "t": ids["step"],
                        "q": queue[queue_key][0],
                        "p": params,
                    },
                )
        alembic("upgrade", "WFE_0004")
        async with engine.connect() as c:
            got = {
                key: (
                    await c.execute(
                        text("SELECT params FROM config.workflow_step_action WHERE uid = :a"),
                        {"a": ids[key]},
                    )
                ).scalar_one()
                for key in ("a_internal", "a_external", "a_kept")
            }
        assert got["a_internal"] == {
            "role": "backfill_internal",
            "user_type": "internal",
            "priority": 7,
        }
        assert (
            got["a_external"]["role"] == "customer_tasks"
            and got["a_external"]["user_type"] == "external"
        )
        assert got["a_kept"]["role"] == "kept.role" and got["a_kept"]["priority"] == 99
    finally:
        alembic("upgrade", "head")
        async with engine.begin() as c:
            await c.execute(
                text("DELETE FROM config.workflow_step_action WHERE workflow_step_uid = :t"),
                {"t": ids["step"]},
            )
            await c.execute(
                text("DELETE FROM config.workflow_step WHERE uid = :t"), {"t": ids["step"]}
            )
            await c.execute(
                text("DELETE FROM config.workflow_version WHERE uid = :v"), {"v": ids["version"]}
            )
            await c.execute(
                text("DELETE FROM config.workflow WHERE uid = :w"), {"w": ids["workflow"]}
            )
            await c.execute(
                text("DELETE FROM config.queue WHERE uid = ANY(CAST(:q AS uuid[]))"),
                {"q": [ids["internal"], ids["external"]]},
            )


async def test_wfe_0007_downgrade_turns_assign_owner_rows_away_and_owners_with_the_column(
    engine: AsyncEngine,
) -> None:
    """Going back removes the ``assign_owner`` prerequisite rows (the old check cannot hold them) and
    the owner column. It does not fail because such a row exists. Going up again has no row and no
    owner: what the downgrade dropped is not restored (documented in the migration)."""
    # The migrated database has no event definitions (nothing seeds them), so the test makes its own.
    definition = "00000000-0000-0000-0bbb-0000000000e7"
    async with engine.begin() as c:
        await c.execute(
            text(
                "INSERT INTO config.event_definition (uid, created_by, updated_by, event_type, source_system, correlation_path) "
                "VALUES (:d, :s, :s, 'wfe0007.downgrade_test', 'test', 'subject.id')"
            ),
            {"d": definition, "s": SYSTEM_USER},
        )
        await c.execute(
            text(
                "INSERT INTO config.event_prerequisite_action (created_by, updated_by, event_definition_uid, position, action_type) "
                "VALUES (:s, :s, :d, 99, 'assign_owner')"
            ),
            {"s": SYSTEM_USER, "d": definition},
        )
    try:
        alembic("downgrade", revision_before("WFE_0007"))
        async with engine.connect() as c:
            left = await scalar(
                c,
                "SELECT count(*) FROM config.event_prerequisite_action WHERE action_type = 'assign_owner'",
            )
            assert left == 0
            assert (
                await scalar(c, HAS_COLUMN, s="runtime", t="onboarding_case", c="owner_user_uid")
                == 0
            )
    finally:
        alembic("upgrade", "head")
    try:
        async with engine.connect() as c:
            assert (
                await scalar(
                    c,
                    "SELECT count(*) FROM config.event_prerequisite_action WHERE action_type = 'assign_owner' AND position = 99",
                )
                == 0
            )
    finally:
        async with engine.begin() as c:
            await c.execute(
                text(
                    "DELETE FROM config.event_prerequisite_action WHERE event_definition_uid = :d"
                ),
                {"d": definition},
            )
            await c.execute(
                text("DELETE FROM config.event_definition WHERE uid = :d"), {"d": definition}
            )
