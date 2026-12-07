"""The first evaluation: it derives the step states and marks the events it was given processed.

Uses the fixtures of ``test_event_api``: a published workflow, each test in a rolled-back
savepoint.
"""

from __future__ import annotations

from typing import Any

import httpx
import pytest
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncSession
from wf_engine.actions import PlannedAction, plan_actions
from wf_engine.condition_eval import EvalContext
from wf_engine.rules import NoRules
from wf_engine.snapshot import parse_snapshot

from app.repository.view import ViewRepository
from app.runtime.claim import pending_events
from app.runtime.evaluation import evaluate_onboarding
from tests.integration.test_event_api import (  # noqa: F401  (fixtures)
    EMAIL,
    client,
    db,
    event,
    initialised,
    one,
    post,
    published,
    start_event,
    started,
)


async def evaluate(db: AsyncConnection, case: str) -> int:  # noqa: F811
    import uuid

    async with AsyncSession(bind=db, join_transaction_mode="create_savepoint") as session:
        events = await pending_events(session, uuid.UUID(case))
        await evaluate_onboarding(session, uuid.UUID(case), events)
        await session.commit()
    return len(events)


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


async def test_the_contact_approval_task_carries_what_sales_ops_needs(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
) -> None:
    response = await post(client, contact_start("006-pay-1"))
    case = str(response.json()["onboarding_case_uid"])
    (task,) = await planned(db, case, "S21")
    assert task.action_type == "create_task" and task.target == "sales_ops"
    assert task.payload["title"] == "Approve the primary contact"
    assert task.payload["context"] == {
        "Contact email": EMAIL,
        "Customer": "Patel Ophthalmology",
        "Opportunity": "006-pay-1",
        "Customer type": "independent_pharmacy",
    }
    assert task.missing == ()


async def test_the_lookups_send_the_legal_name_address_and_npi(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
) -> None:
    case = str((await post(client, contact_start("006-pay-2"))).json()["onboarding_case_uid"])
    by_target = {p.target: p for p in await planned(db, case, "S02")}
    assert set(by_target) == {"lexisnexis.lookup", "hibcc.lookup", "npi.lookup"}
    assert by_target["npi.lookup"].payload["inputs"] == {"npi": "1234567893"}
    assert by_target["lexisnexis.lookup"].payload["inputs"] == {
        "legal_name": "Patel Ophthalmology",
        "address": {"city": "Austin", "state": "TX"},
    }
    assert all(p.missing == () for p in by_target.values())


async def test_a_start_event_without_those_values_leaves_the_lookup_inputs_missing(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
) -> None:
    case = await started(client, "006-pay-3")  # the plain start event has no legal name
    by_target = {p.target: p for p in await planned(db, case, "S02")}
    assert by_target["npi.lookup"].missing == ("npi",)
    assert set(by_target["lexisnexis.lookup"].missing) == {"legal_name", "address"}


# ------------------------------------------------------------ the controller writes its decision
async def rows(db: AsyncConnection, sql: str) -> list[tuple[Any, ...]]:  # noqa: F811
    return [tuple(r) for r in (await db.exec_driver_sql(sql)).all()]


async def step_status(db: AsyncConnection, case: str) -> dict[str, str]:  # noqa: F811
    found = await rows(
        db,
        "SELECT s.code, i.status FROM runtime.workflow_step_instance i "
        "JOIN config.workflow_step s ON s.uid = i.workflow_step_uid "
        f"WHERE i.onboarding_case_uid = '{case}'",
    )
    return {code: status for code, status in found}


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
    response = await post(client, contact_start(opportunity))
    assert response.status_code == 202, response.text
    case = str(response.json()["onboarding_case_uid"])
    await initialised(client, case)  # S02 starts only once S01's records are valid
    return case


async def test_the_first_evaluation_saves_the_steps_and_queues_their_actions(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
) -> None:
    case = await begin(client, "006-ctl-1")
    await evaluate(db, case)
    assert await step_status(db, case) == {
        "S01": "done",  # the helper raised the validation event, S01's done condition
        "S02": "started",
        "S14": "started",
        "S21": "started",
    }
    assert await outbox(db, case) == [
        # S01's four actions that wait only for the onboarding; the others wait for events, and
        # the validation is the last of all
        ("S01", "call_adapter", "onboard.create_account", "pending"),
        ("S01", "call_adapter", "onboard.create_user", "pending"),
        ("S01", "call_adapter", "onboard.record_start_identifiers", "pending"),
        ("S01", "call_adapter", "onboard.record_start_values", "pending"),
        # S01 done starts the onboarding clock, which asks for its warning and breach events
        ("S01", "schedule_event", None, "pending"),
        ("S01", "schedule_event", None, "pending"),
        ("S02", "call_adapter", "hibcc.lookup", "pending"),
        ("S02", "call_adapter", "lexisnexis.lookup", "pending"),
        ("S02", "call_adapter", "npi.lookup", "pending"),
        ("S21", "create_task", "sales_ops", "pending"),
    ]
    times = await rows(
        db,
        "SELECT s.code, i.started_at IS NOT NULL, i.done_at IS NOT NULL "
        "FROM runtime.workflow_step_instance i JOIN config.workflow_step s "
        f"ON s.uid = i.workflow_step_uid WHERE i.onboarding_case_uid = '{case}' ORDER BY s.code",
    )
    assert times == [
        ("S01", True, True),
        ("S02", True, False),
        ("S14", True, False),
        ("S21", True, False),
    ]


async def test_the_queued_task_carries_its_payload_and_a_key_of_its_own(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
) -> None:
    case = await begin(client, "006-ctl-2")
    await evaluate(db, case)
    payload, key, queue = (
        await rows(
            db,
            "SELECT o.payload, o.idempotency_key, q.queue_key FROM runtime.outbox_action o "
            "JOIN config.queue q ON q.uid = o.queue_uid "
            f"WHERE o.onboarding_case_uid = '{case}' AND o.action_type = 'create_task'",
        )
    )[0]
    assert queue == "sales_ops"
    assert payload["title"] == "Approve the primary contact"
    assert payload["context"]["Opportunity"] == "006-ctl-2"
    assert payload["context"]["Customer"] == "Patel Ophthalmology"
    assert payload["onboarding_id"] == case
    assert key.startswith(f"{case}:S21:1:on_start:1:")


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
    # (the two rows share a transaction, hence a timestamp: compare without relying on order)
    assert sorted(logs, key=lambda r: r[1]) == [("event", 0), ("event", 10)], (
        "one log per evaluation"
    )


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
    assert facts["contact_approved"] is False and version_ok
    by_step = {s["step"]: (s["state"], s["saved"]) for s in steps}
    assert by_step["S01"] == ("done", "done")
    assert by_step["S21"] == ("in_progress", "started")
    assert by_step["S05"] == ("waiting", None)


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


async def test_the_sign_in_event_starts_the_customer_intake_step(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
) -> None:
    case = await begin(client, "006-ctl-10")
    await evaluate(db, case)
    assert "S06" not in await step_status(db, case)
    assert (
        await post(client, event("portal.customer.signed_in", {"onboarding_id": case}))
    ).status_code == 202
    await evaluate(db, case)
    status = await step_status(db, case)
    assert status["S06"] == "started"
    assert "S05" not in status, "signing in does not finish customer access: it was never started"
    assert ("S06", "send_notice", None, "pending") in await outbox(db, case)


async def test_the_contact_approval_starts_the_invitation_and_s21_finishes_when_it_is_sent(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
) -> None:
    case = await begin(client, "006-ctl-5")
    await evaluate(db, case)
    approved = event(
        "command_center.contact.decided", {"onboarding_id": case}, status="approved", actor="a.b"
    )
    assert (await post(client, approved)).status_code == 202
    await evaluate(db, case)
    status = await step_status(db, case)
    assert status["S21"] == "started", "approved, but S21 waits for the invitation to be sent"
    assert "S05" not in status, "customer access also needs the launch"
    queued = await outbox(db, case)
    assert len(queued) == 11, "S01's four and its two clock events, S02's three, S21's two"
    assert ("S21", "invite_user", None, "pending") in queued
    sent = event("okta.invitation.sent", {"onboarding_id": case})
    assert (await post(client, sent)).status_code == 202
    await evaluate(db, case)
    assert (await step_status(db, case))["S21"] == "done", "approved and invited"


async def test_a_step_whose_action_inputs_are_missing_needs_attention_and_its_action_is_held(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
) -> None:
    case = await started(client, "006-ctl-6")  # no legal name, address or npi
    await initialised(client, case)
    await evaluate(db, case)
    status = await step_status(db, case)
    assert status["S02"] == "needs_attention" and status["S21"] == "started"
    queued = [(o[0], o[1]) for o in await outbox(db, case) if o[0] != "S01"]
    assert queued == [("S21", "create_task")], "S02's lookups are held; S01's are not its own"
    waiting_on = (
        await rows(
            db,
            "SELECT i.waiting_on FROM runtime.workflow_step_instance i "
            "JOIN config.workflow_step s ON s.uid = i.workflow_step_uid "
            f"WHERE i.onboarding_case_uid = '{case}' AND s.code = 'S02'",
        )
    )[0][0]
    assert set(waiting_on) == {"address", "legal_name", "npi"}
    held = await one(
        db,
        "SELECT count(*) FROM runtime.evaluation_log l, jsonb_array_elements(l.actions) a "
        f"WHERE l.onboarding_case_uid = '{case}' AND (a->>'held')::boolean",
    )
    assert held == 3


async def test_an_onboarding_that_is_not_active_starts_nothing_but_its_events_are_processed(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
) -> None:
    case = await begin(client, "006-ctl-7")
    await db.exec_driver_sql(
        f"UPDATE runtime.onboarding_case SET status = 'on_hold' WHERE uid = '{case}'"
    )
    assert await evaluate(db, case) == 2, "the start event and the one that started S02"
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
    assert len(await outbox(db, first)) == 10 and len(await outbox(db, second)) == 10


async def test_the_launch_starts_s04_an_account_scope_step_and_queues_its_actions(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
) -> None:
    case = await begin(client, "006-ctl-s04")
    await evaluate(db, case)
    assert "S04" not in await step_status(db, case)
    launched = event("command_center.launch.confirmed", {"onboarding_id": case}, actor="a.b")
    assert (await post(client, launched)).status_code == 202
    await evaluate(db, case)
    assert (await step_status(db, case))["S04"] == "started"
    queued = [(o[0], o[1]) for o in await outbox(db, case)]
    assert ("S04", "call_adapter") in queued and ("S04", "create_task") in queued


async def test_the_s04_task_names_the_event_and_that_event_records_the_sap_number(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
) -> None:
    case = await begin(client, "006-ctl-s04b")
    await evaluate(db, case)
    launched = event("command_center.launch.confirmed", {"onboarding_id": case}, actor="a.b")
    assert (await post(client, launched)).status_code == 202
    await evaluate(db, case)
    named = await rows(
        db,
        "SELECT payload->'on_complete'->>'event' FROM runtime.outbox_action "
        f"WHERE onboarding_case_uid = '{case}' AND action_type = 'create_task' "
        "AND payload->>'step' = 'S04'",
    )
    assert named == [("salesforce.account.number_returned",)]
    number = event(
        "salesforce.account.number_returned",
        {"onboarding_id": case},
        values={"sap_account_number": "SAP-0001"},
    )
    assert (await post(client, number)).status_code == 202
    await evaluate(db, case)
    assert (await step_status(db, case))["S04"] == "done"


async def test_s13_a_form_scope_step_starts_once_its_inputs_are_in_and_queues_its_actions(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
) -> None:
    import uuid

    from app.rules.mock import MockRules

    async def evaluate_with_rules() -> None:
        async with AsyncSession(bind=db, join_transaction_mode="create_savepoint") as session:
            events = await pending_events(session, uuid.UUID(case))
            await evaluate_onboarding(session, uuid.UUID(case), events, MockRules())
            await session.commit()

    case = await begin(client, "006-ctl-s13")
    await evaluate_with_rules()
    assert "S13" not in await step_status(db, case)
    number = event(
        "salesforce.account.number_returned",
        {"onboarding_id": case},
        values={"sap_account_number": "SAP-0001"},
    )
    hin = event("hibcc.hin.issued", {"onboarding_id": case}, identifiers={"hin": "HIN0001"})
    assert (await post(client, number)).status_code == 202
    assert (await post(client, hin)).status_code == 202
    await evaluate_with_rules()
    assert (await step_status(db, case))["S13"] == "started"
    queued = [(o[0], o[1], o[2]) for o in await outbox(db, case) if o[0] == "S13"]
    assert ("S13", "call_adapter", "docusign.send_declarations") in queued
    assert ("S13", "create_task", "gpo_team") in queued
    scope = await rows(
        db,
        "SELECT i.scope, i.scope_document_key FROM runtime.workflow_step_instance i "
        "JOIN config.workflow_step s ON s.uid = i.workflow_step_uid "
        f"WHERE i.onboarding_case_uid = '{case}' AND s.code = 'S13'",
    )
    assert scope == [("form", "manufacturer_declarations")]


async def test_s07_checks_the_dea_number_once_and_the_answer_marks_it_passed(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
) -> None:
    values = {
        "primary_contact_email": EMAIL,
        "legal_name": "Patel Ophthalmology",
        "address": {"city": "Austin", "state": "TX"},
        "dea_number": "AB1234563",
        "specialty": "ophthalmology",
    }
    start = start_event("006-ctl-s07", values=values, identifiers={"npi": "1234567893"})
    response = await post(client, start)
    assert response.status_code == 202, response.text
    case = str(response.json()["onboarding_case_uid"])

    async def checks() -> list[tuple[Any, ...]]:
        return await rows(
            db,
            "SELECT payload->'inputs'->>'field_key', status, workflow_step_instance_uid IS NULL "
            f"FROM runtime.outbox_action WHERE onboarding_case_uid = '{case}' "
            "AND payload->>'operation' = 'value_sources.check_value'",
        )

    async def status() -> list[tuple[Any, ...]]:
        return await rows(
            db,
            "SELECT v.validation_status FROM runtime.onboarding_case_value v "
            "JOIN config.data_field f ON f.uid = v.data_field_uid "
            f"WHERE v.onboarding_case_uid = '{case}' AND f.field_key = 'dea_number' "
            "AND v.is_current",
        )

    await evaluate(db, case)
    assert await checks() == [("dea_number", "pending", True)], "S07 is no step: no instance"
    assert "S07" not in await step_status(db, case)
    await evaluate(db, case)
    assert len(await checks()) == 1, "the same value is not checked twice"
    answer = event(
        "value_sources.value.checked",
        {"onboarding_id": case},
        status="passed",
        data={"field_key": "dea_number"},
    )
    assert (await post(client, answer)).status_code == 202
    assert await status() == [("passed",)]
    await evaluate(db, case)
    assert len(await checks()) == 1, "a checked value is not checked again"
