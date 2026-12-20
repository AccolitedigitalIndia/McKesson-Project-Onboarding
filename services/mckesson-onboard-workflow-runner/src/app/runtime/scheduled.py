"""Delivering the events that were scheduled for later: they arrive through the event door.

A ``schedule_event`` action saves a ``runtime.scheduled_event`` row
(executor/senders/schedule_event.py).
Delivering one is raising the event: ``accept_event`` records it in the inbox exactly like an event
from an outside system, and the controller then responds to it. Nothing here decides what the event
means, and nothing here watches the clock. The carrier is the case's Temporal workflow: it keeps a
timer for each open row and calls ``deliver_one`` (the ``deliver_scheduled_event`` activity) when
the timer runs out. ``deliver_due`` raises every due row of a case (or of all) in one call, for
the Workflow Runner and for tests; ``alert_overdue`` counts the rows that are late or failed.

An event is delivered once: its ``dedupe_key`` is the inbox dedupe key, and the row is marked
``delivered`` in the same transaction, so a repeat or a second carrier changes nothing. An event
that
arrives after what it was about has ended (a reminder for a step that is done) finds no action that
watches for it: the controller ignores it, so nothing has to be cancelled.
"""

from __future__ import annotations

import asyncio
import time
import uuid
from datetime import datetime

from mckesson_logging import get_logger
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError, InterfaceError, OperationalError
from sqlalchemy.ext.asyncio import AsyncSession

from app.carriers import ScheduledTimer, TimerCarrier
from app.errors import is_outage
from app.repository.intake import IntakeRepository
from app.runtime.actions import ActionFactory
from app.runtime.inbox import Sessions
from app.runtime.intake import accept_event
from app.schemas import EventIn, Subject

log = get_logger(__name__)

_DUE = """
    SELECT uid, onboarding_case_uid, event_type, dedupe_key
    FROM runtime.scheduled_event
    WHERE status = 'scheduled' AND due_at <= COALESCE(:now, now())
      AND uid <> ALL(:skip)
      AND (CAST(:case AS uuid) IS NULL OR onboarding_case_uid = CAST(:case AS uuid))
    ORDER BY due_at, uid
    FOR UPDATE SKIP LOCKED
    LIMIT 1
"""


async def deliver_due(
    sessions: Sessions,
    factory: ActionFactory,
    *,
    case_uid: uuid.UUID | None = None,
    now: datetime | None = None,
) -> int:
    """Raise every scheduled event that is due (of one onboarding, if ``case_uid`` is given).
    Each is its own transaction. Returns how many were delivered."""
    delivered = 0
    skip: list[uuid.UUID] = []  # failed in this call: not picked again, whatever marking them did
    while True:
        async with sessions() as session:
            row = (
                await session.execute(text(_DUE), {"now": now, "case": case_uid, "skip": skip})
            ).first()
            if row is None:
                return delivered
            uid, case, event_type, dedupe_key = row
            try:
                await _raise(session, factory, case, event_type, dedupe_key)
                await session.execute(
                    text(
                        "UPDATE runtime.scheduled_event SET status = 'delivered', "
                        "delivered_at = now() WHERE uid = :u"
                    ),
                    {"u": uid},
                )
                await session.commit()
            except Exception as exc:
                # One event that cannot be raised must not stop the ones after it: set it aside as
                # ``failed`` (with the error's type, never its message) and carry on.
                await session.rollback()
                skip.append(uid)
                log.error(
                    "scheduled_event_failed",
                    scheduled_event_uid=str(uid),
                    event_type=event_type,
                    onboarding_case_uid=str(case),
                    error_type=type(exc).__name__,
                    exc_info=True,
                )
                await _set_aside(sessions, uid, type(exc).__name__)
                continue
        delivered += 1
        log.info("scheduled_event_delivered", event_type=event_type, onboarding_case_uid=str(case))


def is_transient(exc: BaseException) -> bool:
    """True for a failure that a later try can cure: an outage of the user-service or the
    configurator-service, a database connection that dropped or timed out, or a network timeout.
    Anything else (a refused event, bad data, a bug) is permanent for this event."""
    if isinstance(exc, DBAPIError) and exc.connection_invalidated:
        return True
    if isinstance(exc, OperationalError):
        # Only a connection-class failure (SQLSTATE 08 connection, 57P server shutdown) is a
        # blip: a statement or lock timeout of the event's own SQL would fail again for good.
        state = str(getattr(exc.orig, "sqlstate", None) or getattr(exc.orig, "pgcode", "") or "")
        return state[:2] == "08" or state.startswith("57P") or not state
    return is_outage(exc) or isinstance(exc, (InterfaceError, TimeoutError, ConnectionError))


async def deliver_one(sessions: Sessions, factory: ActionFactory, uid: uuid.UUID) -> float:
    """Raise one scheduled event if it is due (for a timer that Temporal kept). Returns the seconds
    still to wait: 0 when it was delivered now, or is gone (delivered, cancelled, failed).

    A transient failure (``is_transient``) is raised again, so the Temporal activity retries it and
    the event stays ``scheduled``: a database blip or an outage must not lose an SLA or escalation
    timer. If the retries run out, the case's workflow logs it, looks at the case again and starts
    a new timer for the row that is still open. Only a permanent failure sets the event aside."""
    async with sessions() as session:
        row = (
            await session.execute(
                text(
                    "SELECT onboarding_case_uid, event_type, dedupe_key, "
                    "extract(epoch FROM due_at - now()) FROM runtime.scheduled_event "
                    "WHERE uid = :u AND status = 'scheduled' FOR UPDATE SKIP LOCKED"
                ),
                {"u": uid},
            )
        ).first()
        if row is None:
            return 0.0
        case, event_type, dedupe_key, left = row
        if left is not None and float(left) > 0:
            return float(left)  # moved later (a hold) or the clocks differ a little: wait again
        try:
            await _raise(session, factory, case, event_type, dedupe_key)
            await session.execute(
                text(
                    "UPDATE runtime.scheduled_event SET status = 'delivered', "
                    "delivered_at = now() WHERE uid = :u"
                ),
                {"u": uid},
            )
            await session.commit()
        except Exception as exc:
            transient = is_transient(exc)  # decided before the rollback, which can itself raise
            await session.rollback()
            if transient:
                log.warning(
                    "scheduled_event_delivery_retry",
                    scheduled_event_uid=str(uid),
                    event_type=event_type,
                    onboarding_case_uid=str(case),
                    error_type=type(exc).__name__,
                )
                raise  # the event stays ``scheduled``; the activity's retry policy tries again
            # as ``deliver_due`` does: set the one event aside (an alert shows it)
            log.error(
                "scheduled_event_failed",
                scheduled_event_uid=str(uid),
                event_type=event_type,
                onboarding_case_uid=str(case),
                error_type=type(exc).__name__,
                exc_info=True,
            )
            await _set_aside(sessions, uid, type(exc).__name__)
            return 0.0
    log.info("scheduled_event_delivered", event_type=event_type, onboarding_case_uid=str(case))
    return 0.0


async def _set_aside(sessions: Sessions, uid: uuid.UUID, error_type: str) -> None:
    """Mark the event ``failed`` in its own transaction. Never raises: if even this fails, the row
    stays ``scheduled`` and is only skipped for the rest of this call (it is logged either way)."""
    try:
        async with sessions() as session:
            await session.execute(
                text(
                    "UPDATE runtime.scheduled_event SET status = 'failed', failure_reason = :e "
                    "WHERE uid = :u AND status = 'scheduled'"
                ),
                {"u": uid, "e": error_type},
            )
            await session.commit()
    except Exception:
        log.exception("scheduled_event_not_marked_failed", scheduled_event_uid=str(uid))


async def _raise(
    session: AsyncSession,
    factory: ActionFactory,
    case: uuid.UUID,
    event_type: str,
    dedupe_key: str,
) -> None:
    await accept_event(
        IntakeRepository(session),
        EventIn(
            event_type=event_type,
            dedupe_key=dedupe_key,
            subject=Subject(onboarding_id=case),
        ),
        factory,
        commit=False,
        caller_kind="system",
        description="Scheduled event arrived",
    )


REPUBLISH_DEADLINE_SECONDS = 60.0  # the whole pass: it runs at start, before the app serves
REPUBLISH_CALL_SECONDS = 10.0  # one publish
REPUBLISH_MAX_FAILURES_IN_A_ROW = 5  # Service Bus is down: stop, do not try every row


async def republish_scheduled(
    sessions: Sessions,
    timers: TimerCarrier,
    *,
    case_uid: uuid.UUID | None = None,
    deadline_seconds: float = REPUBLISH_DEADLINE_SECONDS,
    per_call_seconds: float = REPUBLISH_CALL_SECONDS,
    max_consecutive_failures: int = REPUBLISH_MAX_FAILURES_IN_A_ROW,
) -> int:
    """Hand every row still ``scheduled`` to the carrier once. For the cut-over to Service Bus
    (``WORKER_TIMER_REPUBLISH_ON_START=true``): rows saved while no carrier was set were never
    published and, with the poller off, nothing would ever deliver them. Repeating it is harmless:
    the dedupe key is the message id, the door delivers a key once, and a timer for a row
    that is no longer ``scheduled`` is not sent.

    It runs before the app serves, so it is bounded: one publish may take ``per_call_seconds``,
    the whole pass ``deadline_seconds``, and it gives up after ``max_consecutive_failures`` failures
    in a row (Service Bus is down: one line says so, not one traceback per row). Whatever was not
    sent stays ``scheduled``: start again with the flag on, or let the overdue alert show it.
    Returns how many were sent."""
    async with sessions() as session:
        due = (
            await session.execute(
                text(
                    "SELECT onboarding_case_uid, event_type, dedupe_key, due_at "
                    "FROM runtime.scheduled_event WHERE status = 'scheduled' "
                    "AND (CAST(:case AS uuid) IS NULL "
                    "OR onboarding_case_uid = CAST(:case AS uuid)) "
                    "ORDER BY due_at, uid"
                ),
                {"case": case_uid},
            )
        ).all()
    began = time.monotonic()
    sent = 0
    failed = 0
    in_a_row = 0
    stopped_because: str | None = None
    for case, event_type, dedupe_key, due_at in due:
        if time.monotonic() - began >= deadline_seconds:
            stopped_because = "deadline"
            break
        try:
            async with asyncio.timeout(per_call_seconds):
                await timers.schedule(
                    ScheduledTimer(
                        event_type=event_type,
                        onboarding_case_uid=case,
                        dedupe_key=dedupe_key,
                        due_at=due_at,
                    )
                )
        except Exception as exc:
            failed += 1
            in_a_row += 1
            log.warning(
                "timer_republish_failed",
                event_type=event_type,
                onboarding_case_uid=str(case),
                error_type=type(exc).__name__,
            )
            if in_a_row >= max_consecutive_failures:
                stopped_because = "failures_in_a_row"
                break
            continue
        in_a_row = 0
        sent += 1
    if stopped_because is not None:
        log.error(
            "timer_republish_stopped",
            reason=stopped_because,
            found=len(due),
            sent=sent,
            failed=failed,
            not_tried=len(due) - sent - failed,
        )
    log.info("timers_republished", found=len(due), sent=sent, failed=failed)
    return sent


_OVERDUE = """
    SELECT
      count(*) FILTER (
        WHERE status = 'scheduled' AND due_at < now() - make_interval(secs => :grace)
      ),
      count(*) FILTER (WHERE status = 'failed')
    FROM runtime.scheduled_event
"""

DEFAULT_SCHEDULER_INTERVAL_SECONDS = 30.0
DEFAULT_OVERDUE_GRACE_SECONDS = 300.0
# a failed row is not retried: the alert repeats every 15 minutes, not on every pass
DEFAULT_ALERT_EVERY_SECONDS = 900.0


async def alert_overdue(sessions: Sessions, grace_seconds: float) -> tuple[int, int]:
    """Count the events still ``scheduled`` well past their due time and the ``failed`` ones, and
    log a warning for each kind found (the alert hook of ADR-0005: a reminder that never fires has
    to be seen). Returns ``(overdue, failed)``."""
    async with sessions() as session:
        overdue, failed = (await session.execute(text(_OVERDUE), {"grace": grace_seconds})).one()
    if overdue:
        log.warning("scheduled_events_overdue", count=int(overdue), grace_seconds=grace_seconds)
    if failed:
        log.warning("scheduled_events_failed_waiting", count=int(failed))
    return int(overdue), int(failed)
