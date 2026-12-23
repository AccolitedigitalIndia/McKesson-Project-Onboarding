"""One evaluation of one onboarding: what the consumer runs for each onboarding it claims.

Read the pinned snapshot and the saved state, call ``workflow_engine.evaluate`` for the Decision,
save it (step instances, outbox rows, evaluation log) and mark the events it was given as processed.

It follows the contract of ``runtime/inbox.py``: it works in the session it is given (which holds
the onboarding's lock), it does not commit, and it leaves no event ``new``. If it raises, nothing it
wrote is kept and the events are tried again.

If it queued actions it signals the action executor (``notify_outbox``), the way the listener
signals this consumer.

The Decision also carries the SLA clock events. Time is not a trigger: a ``schedule_event`` action
becomes a ``runtime.scheduled_event`` (executor/senders/schedule_event.py), and when it is due it
arrives as an ordinary event (``runtime/scheduled.py``).

An onboarding on hold is evaluated only for the actions that say ``while_held`` (see
``evaluate_held``); one that is cancelled, complete or postponed is not evaluated.

Not yet: postponed, steps of the other scopes, a rule
engine (``NoRules``: a step that depends on a rule stays waiting). Nothing here logs an event, a
value or a payload: ids and counts only (ADR-0005).
"""

from __future__ import annotations

import time
import uuid
from datetime import UTC, datetime

from mckesson_logging import get_logger
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession
from workflow_engine.case_status import plan_status
from workflow_engine.controller import evaluate, evaluate_held
from workflow_engine.rules import NoRules, RuleEvaluator
from workflow_engine.snapshot import Snapshot
from workflow_engine.steps import StepsDoNotSettle

from app.clients.onboarding_settings import OnboardingSettingsSource, read_settings
from app.executor.outbox import notify_outbox
from app.onboarding_settings_overlay import apply_onboarding_settings
from app.repository.intake import SYSTEM
from app.repository.snapshots import load_snapshot
from app.repository.view import LoadedState, ViewRepository
from app.repository.writes import DecisionWriter
from app.runtime.claim import PendingEvent

log = get_logger(__name__)


async def _snapshot(
    repo: ViewRepository, case_uid: uuid.UUID, settings_source: OnboardingSettingsSource | None
) -> Snapshot:
    """The pinned snapshot, with the current onboarding settings applied (MPL-1081/1082).

    ``settings_source`` None: the snapshot as published. With no copy of the settings ever read,
    the 503 ``service_unavailable`` outage error is raised and the event is evaluated again later,
    without counting an attempt (see ``OnboardingSettingsClient``)."""
    snapshot = await load_snapshot(repo, case_uid)
    if settings_source is None:
        return snapshot
    return apply_onboarding_settings(snapshot, await read_settings(settings_source))


async def _mark_processed(session: AsyncSession, events: list[PendingEvent]) -> None:
    if events:
        await session.execute(
            text(
                "UPDATE runtime.event_inbox SET status = 'processed', processed_at = now(), "
                "updated_by = :sys WHERE uid = ANY(:u) AND status = 'new'"
            ),
            {"sys": SYSTEM, "u": [e.inbox_uid for e in events]},
        )


async def _evaluate_held(
    session: AsyncSession,
    case_uid: uuid.UUID,
    events: list[PendingEvent],
    loaded: LoadedState,
    rules: RuleEvaluator | None,
    started: float,
    settings_source: OnboardingSettingsSource | None = None,
) -> None:
    """An onboarding on hold: only the actions that say what to do while held (an expiry's
    response runs, a reminder that came due is dropped). Nothing starts or finishes."""
    snapshot = await _snapshot(ViewRepository(session), case_uid, settings_source)
    decision = evaluate_held(snapshot, loaded.state, datetime.now(UTC), rules or NoRules())
    duration_ms = round((time.perf_counter() - started) * 1000)
    saved = await DecisionWriter(session).save(
        case_uid, decision, "event", events[-1].inbox_uid if events else None, duration_ms
    )
    await _mark_processed(session, events)
    if saved.actions_queued:
        await notify_outbox(session)
    log.info(
        "onboarding_decided_while_held",
        onboarding_case_uid=str(case_uid),
        events=len(events),
        actions_queued=saved.actions_queued,
        actions_skipped=len(decision.skipped),
        duration_ms=duration_ms,
    )


async def evaluate_onboarding(
    session: AsyncSession,
    case_uid: uuid.UUID,
    events: list[PendingEvent],
    rules: RuleEvaluator | None = None,
    settings_source: OnboardingSettingsSource | None = None,
) -> None:
    started = time.perf_counter()
    repo = ViewRepository(session)
    case = await repo.workflow_unscoped(case_uid)
    if case is None:
        raise LookupError("the onboarding does not exist")
    loaded = await repo.state(case_uid)
    if case.status != "active":
        # held, postponed, cancelled or complete: nothing starts. The one thing that can happen
        # is a request to change the status (resume, cancel), which is applied here, because the
        # controller is not run for an onboarding that is not active. Anything else is recorded
        # and looked at again at the first evaluation after it is active again.
        change, ignored = plan_status(loaded.state)
        if ignored:
            log.info("case_status_request_ignored", onboarding_case_uid=str(case_uid), why=ignored)
        if change is not None:
            await DecisionWriter(session).apply_status(case_uid, case.tenant_uid, change)
            log.info(
                "case_status_changed",
                onboarding_case_uid=str(case_uid),
                previous=change.previous,
                status=change.status,
            )
        if change is None and case.status == "on_hold":
            await _evaluate_held(session, case_uid, events, loaded, rules, started, settings_source)
            return
        if change is None or change.status != "active":
            await _mark_processed(session, events)
            log.info(
                "onboarding_evaluation_skipped",
                onboarding_case_uid=str(case_uid),
                status=change.status if change else case.status,
                events=len(events),
            )
            return
        loaded = await repo.state(case_uid)  # now active: carry on and evaluate it
    snapshot = await _snapshot(repo, case_uid, settings_source)
    # TODO(rules-engine): NoRules is a stub that answers False for every rule, and WORKER_RULES=mock
    # a mock of one rule. Pass the real rules engine here (see workflow_engine/rules.py).
    try:
        decision = evaluate(snapshot, loaded.state, datetime.now(UTC), rules or NoRules())
    except StepsDoNotSettle:
        # the published workflow cannot settle (done steps flip back and forth): a definition
        # fault, not this case's. Logged by name; the handler fails and the events stay unprocessed.
        log.error("workflow_steps_do_not_settle", onboarding_case_uid=str(case_uid))
        raise
    for clock in decision.clocks_not_scheduled:
        log.warning(
            "sla_clock_not_scheduled",
            onboarding_case_uid=str(case_uid),
            clock=clock,
            reason="calendar_or_target_unusable",
        )
    if decision.status_ignored:
        log.info(
            "case_status_request_ignored",
            onboarding_case_uid=str(case_uid),
            why=decision.status_ignored,
        )
    duration_ms = round((time.perf_counter() - started) * 1000)
    saved = await DecisionWriter(session).save(
        case_uid,
        decision,
        "event",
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
