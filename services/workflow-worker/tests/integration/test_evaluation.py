"""The first evaluation: it derives the step states and marks the events it was given processed.

Uses the fixtures of ``test_event_api``: a published workflow, each test in a rolled-back
savepoint.
"""

from __future__ import annotations

from typing import Any

import httpx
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
            "npi": "1234567893",
        },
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
        "Tenant": "Patel Ophthalmology",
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
