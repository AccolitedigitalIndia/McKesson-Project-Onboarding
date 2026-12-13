"""The first evaluation: it derives the step states and marks the events it was given processed.

Uses the fixtures of ``test_event_api``: a published workflow, each test in a rolled-back
savepoint.
"""

from __future__ import annotations

from typing import Any

import httpx
import pytest
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncSession
from workflow_engine.actions import PlannedAction, plan_actions
from workflow_engine.condition_eval import EvalContext
from workflow_engine.rules import NoRules
from workflow_engine.snapshot import parse_snapshot

from app.repository.view import ViewRepository
from itests.helpers import (  # noqa: F401  (also imported from here by other modules)
    evaluate,
    rows,
    step_status,
)
from itests.test_event_api import (  # noqa: F401  (fixtures)
    EMAIL,
    event,
    initialised,
    one,
    post,
    start_event,
    started,
)


async def test_the_evaluation_marks_the_events_it_was_given_processed(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
) -> None:
    case = await started(client, "006-eval-1")
    assert (
        await post(client, event("portal.customer.signed_in", {"onboarding_id": case}))
    ).status_code == 202
    assert await evaluate(db, case) == 2
    assert (
        await one(
            db,
            f"SELECT count(*) FROM runtime.event_inbox WHERE onboarding_case_uid = '{case}' "
            "AND status = 'processed' AND processed_at IS NOT NULL",
        )
        == 2
    )
    assert (
        await one(
            db,
            f"SELECT count(*) FROM runtime.event_inbox WHERE onboarding_case_uid = '{case}' "
            "AND status = 'new'",
        )
        == 0
    )


async def test_with_no_events_it_changes_nothing(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
) -> None:
    case = await started(client, "006-eval-2")
    await evaluate(db, case)
    assert await evaluate(db, case) == 0, "the first evaluation took the start event"


# ----------------------------------------------------------------- the action payloads of E01
async def planned(
    db: AsyncConnection,  # noqa: F811
    case: str,
    step: str,
) -> list[PlannedAction]:
    import uuid

    async with AsyncSession(bind=db, join_transaction_mode="create_savepoint") as session:
        repo = ViewRepository(session)
        snapshot = parse_snapshot(await repo.snapshot_json(uuid.UUID(case)))
        state = (await repo.state(uuid.UUID(case))).state
    ctx = EvalContext(snapshot, state, NoRules())
    return plan_actions(snapshot.step(step), ctx, run_no=1, fires_when="on_start")


def contact_start(opportunity: str) -> dict[str, Any]:
    return start_event(
        opportunity,
        values={
            "primary_contact_email": EMAIL,
            "legal_name": "Patel Ophthalmology",
            "address": {"city": "Austin", "state": "TX"},
        },
        identifiers={"npi": "1234567893"},
    )


async def outbox(db: AsyncConnection, case: str) -> list[tuple[Any, ...]]:  # noqa: F811
    return await rows(
        db,
        "SELECT s.code, o.action_type, coalesce(o.payload->>'queue', o.payload->>'operation'), "
        "o.status FROM runtime.outbox_action o "
        "JOIN runtime.workflow_step_instance i ON i.uid = o.workflow_step_instance_uid "
        "JOIN config.workflow_step s ON s.uid = i.workflow_step_uid "
        f"WHERE o.onboarding_case_uid = '{case}' ORDER BY s.code, o.payload->>'operation'",
    )


async def begin(client: httpx.AsyncClient, opportunity: str) -> str:  # noqa: F811
    response = await post(client, start_event(opportunity))
    assert response.status_code == 202, response.text
    return str(response.json()["onboarding_case_uid"])


async def test_the_first_evaluation_saves_the_steps_and_queues_their_actions(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
) -> None:
    case = await begin(client, "006-ctl-1")
    await evaluate(db, case)
    assert await step_status(db, case) == {"S01": "started"}
    assert await outbox(db, case) == [
        # S01's four actions that wait only for the onboarding; the rest wait for events or facts
        ("S01", "call_adapter", "onboard.create_account", "pending"),
        ("S01", "call_adapter", "onboard.create_user", "pending"),
        ("S01", "call_adapter", "onboard.record_start_identifiers", "pending"),
        ("S01", "call_adapter", "onboard.record_start_values", "pending"),
    ]
    times = await rows(
        db,
        "SELECT s.code, i.started_at IS NOT NULL, i.done_at IS NOT NULL "
        "FROM runtime.workflow_step_instance i JOIN config.workflow_step s "
        f"ON s.uid = i.workflow_step_uid WHERE i.onboarding_case_uid = '{case}' ORDER BY s.code",
    )
    assert times == [("S01", True, False)]


async def test_a_second_evaluation_of_the_same_state_writes_no_step_and_queues_nothing(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
) -> None:
    case = await begin(client, "006-ctl-3")
    await evaluate(db, case)
    before = (await step_status(db, case), await outbox(db, case))
    unrelated = event("portal.users.changed", {"onboarding_id": case})  # no step reads it
    assert (await post(client, unrelated)).status_code == 202
    assert await evaluate(db, case) == 1
    assert (await step_status(db, case), await outbox(db, case)) == before
    logs = await rows(
        db,
        "SELECT trigger_kind, jsonb_array_length(actions) FROM runtime.evaluation_log "
        f"WHERE onboarding_case_uid = '{case}'",
    )
    # one log per evaluation. The controller plans the same four again; they have the same keys,
    # so none is queued twice (the outbox above is unchanged)
    assert logs == [("event", 4), ("event", 4)]


async def test_the_evaluation_log_says_which_facts_were_true_and_where_each_step_stood(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
) -> None:
    case = await begin(client, "006-ctl-4")
    await evaluate(db, case)
    facts, steps, version_ok = (
        await rows(
            db,
            "SELECT facts, step_results, workflow_version_uid IS NOT NULL "
            f"FROM runtime.evaluation_log WHERE onboarding_case_uid = '{case}'",
        )
    )[0]
    assert facts["onboarding_exists"] is True and facts["released"] is False and version_ok
    by_step = {s["step"]: (s["state"], s["saved"]) for s in steps}
    assert by_step["S01"] == ("in_progress", "started")
    assert by_step["S02"] == ("waiting", None)


async def test_the_controller_signals_the_executor_only_when_it_queued_actions(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    signals: list[int] = []

    async def recorder(session: AsyncSession) -> None:
        signals.append(1)

    monkeypatch.setattr("app.runtime.evaluation.notify_outbox", recorder)
    case = await begin(client, "006-ctl-sig")
    await evaluate(db, case)
    assert signals == [1], "four actions were queued"
    unrelated = event("portal.users.changed", {"onboarding_id": case})  # no step reads it
    assert (await post(client, unrelated)).status_code == 202
    await evaluate(db, case)
    assert signals == [1], "nothing was queued the second time, so no signal"


async def test_an_onboarding_that_is_not_active_starts_nothing_but_its_events_are_processed(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
) -> None:
    case = await begin(client, "006-ctl-7")
    await db.exec_driver_sql(
        f"UPDATE runtime.onboarding_case SET status = 'on_hold' WHERE uid = '{case}'"
    )
    assert await evaluate(db, case) == 1, "the start event"
    assert await step_status(db, case) == {}
    assert await outbox(db, case) == []
    unprocessed = await one(
        db,
        "SELECT count(*) FROM runtime.event_inbox "
        f"WHERE onboarding_case_uid = '{case}' AND status <> 'processed'",
    )
    assert unprocessed == 0


async def test_two_onboardings_with_the_same_inputs_each_get_their_own_actions(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
) -> None:
    first, second = await begin(client, "006-ctl-8"), await begin(client, "006-ctl-9")
    await evaluate(db, first)
    await evaluate(db, second)
    assert len(await outbox(db, first)) == 4 and len(await outbox(db, second)) == 4
