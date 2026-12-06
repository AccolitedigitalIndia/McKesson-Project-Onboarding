"""One evaluation of one onboarding: what the consumer runs for each onboarding it claims.

Read the pinned snapshot and the saved state, call ``wf_engine.evaluate`` for the Decision, save it
(step instances, outbox rows, evaluation log) and mark the events it was given as processed.

It follows the contract of ``runtime/inbox.py``: it works in the session it is given (which holds
the onboarding's lock), it does not commit, and it leaves no event ``new``. If it raises, nothing it
wrote is kept and the events are tried again.

If it queued actions it signals the action executor (``notify_outbox``), the way the listener
signals this consumer.

The Decision also carries the timers to save, the SLA clock events and the next wake-up
(``onboarding_case.next_wake_up``). Nothing polls it: a caller wakes the onboarding
(``runtime/timers.py``) and the evaluation that follows is the one that fires the timer
(``wf_engine/timers.py``).

Not yet: the onboarding status, steps of the other scopes, a rule
engine (``NoRules``: a step that depends on a rule stays waiting). Nothing here logs an event, a
value or a payload: ids and counts only (ADR-0005).
"""

from __future__ import annotations

import time
import uuid
from datetime import UTC, datetime

from onboard_logging import get_logger
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession
from wf_engine.controller import evaluate
from wf_engine.rules import NoRules, RuleEvaluator

from app.executor.outbox import notify_outbox
from app.repository.intake import SYSTEM
from app.repository.snapshots import load_snapshot
from app.repository.view import ViewRepository
from app.repository.writes import DecisionWriter
from app.runtime.claim import PendingEvent

log = get_logger(__name__)


async def _mark_processed(session: AsyncSession, events: list[PendingEvent]) -> None:
    if events:
        await session.execute(
            text(
                "UPDATE runtime.event_inbox SET status = 'processed', processed_at = now(), "
                "updated_by = :sys WHERE uid = ANY(:u) AND status = 'new'"
            ),
            {"sys": SYSTEM, "u": [e.inbox_uid for e in events]},
        )


async def evaluate_onboarding(
    session: AsyncSession,
    case_uid: uuid.UUID,
    events: list[PendingEvent],
    rules: RuleEvaluator | None = None,
) -> None:
    started = time.perf_counter()
    repo = ViewRepository(session)
    case = await repo.workflow(case_uid)
    if case is None:
        raise LookupError("the onboarding does not exist")
    if case.status != "active":
        # held, postponed, cancelled or complete: the events are recorded, nothing starts, and no
        # timer fires. They are looked at again at the first evaluation after it is active again.
        await _mark_processed(session, events)
        log.info(
            "onboarding_evaluation_skipped",
            onboarding_case_uid=str(case_uid),
            status=case.status,
            events=len(events),
        )
        return
    snapshot = await load_snapshot(repo, case_uid)
    loaded = await repo.state(case_uid)
    # TODO(rules-engine): NoRules is a stub that answers False for every rule, and WORKER_RULES=mock
    # a mock of one rule. Pass the real rules engine here (see wf_engine/rules.py).
    decision = evaluate(snapshot, loaded.state, datetime.now(UTC), rules or NoRules())
    duration_ms = round((time.perf_counter() - started) * 1000)
    saved = await DecisionWriter(session).save(
        case_uid,
        decision,
        "event" if events else "timer",
        events[-1].inbox_uid if events else None,
        duration_ms,
    )
    await _mark_processed(session, events)
    if saved.actions_queued:
        await notify_outbox(session)  # the executor wakes when this transaction commits
    log.info(
        "onboarding_decided",
        onboarding_case_uid=str(case_uid),
        events=len(events),
        steps_changed=saved.steps,
        actions_queued=saved.actions_queued,
        actions_held=saved.actions_held,
        duration_ms=duration_ms,
    )
