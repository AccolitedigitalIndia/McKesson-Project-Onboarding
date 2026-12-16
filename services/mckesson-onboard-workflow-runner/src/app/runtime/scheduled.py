"""Delivering the events that were scheduled for later: they arrive through the event door.

A ``schedule_event`` action saves a ``runtime.scheduled_event`` row
(executor/senders/schedule_event.py).
Delivering one is raising the event: ``accept_event`` records it in the inbox exactly like an event
from an outside system, and the controller then responds to it. Nothing here decides what the event
means, and nothing watches the clock: whatever carries the event at its due time calls
``deliver_due``. The carrier that ships with the worker is ``run_scheduler``: a loop that polls the
table every ``SCHEDULER_INTERVAL_SECONDS`` (``WORKER_SCHEDULER_ENABLED=true``) and alerts on rows
that are overdue or failed. A message-bus carrier (Azure Service Bus scheduled messages) would call
``deliver_due`` the same way. The Workflow Runner also calls it on request.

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
from sqlalchemy.ext.asyncio import AsyncSession

from app.carriers import ScheduledTimer, TimerCarrier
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


async def run_scheduler(
    sessions: Sessions,
    factory: ActionFactory,
    *,
    interval_seconds: float = DEFAULT_SCHEDULER_INTERVAL_SECONDS,
    overdue_grace_seconds: float = DEFAULT_OVERDUE_GRACE_SECONDS,
    alert_every_seconds: float = DEFAULT_ALERT_EVERY_SECONDS,
    stop: asyncio.Event,
) -> None:
    """The carrier: deliver what is due, check for what is overdue or failed, wait, repeat until
    ``stop`` is set. Several workers can run it: a row is claimed ``FOR UPDATE SKIP LOCKED`` and
    delivered once (its ``dedupe_key`` is the inbox dedupe key)."""
    log.info("scheduler_started", interval_seconds=interval_seconds)
    last_alert: float | None = None
    while not stop.is_set():
        began = time.monotonic()
        try:
            delivered = await deliver_due(sessions, factory)
            # nothing retries or clears a ``failed`` row, so the alert repeats on its own clock
            if last_alert is None or began - last_alert >= alert_every_seconds:
                await alert_overdue(sessions, overdue_grace_seconds)
                last_alert = began
        except Exception:
            log.exception("scheduler_pass_failed")  # the database is unreachable, most likely
        else:
            (log.info if delivered else log.debug)(
                "scheduler_passed",
                delivered=delivered,
                duration_ms=round((time.monotonic() - began) * 1000, 2),
            )
        try:
            await asyncio.wait_for(stop.wait(), interval_seconds)
        except TimeoutError:
            pass
    log.info("scheduler_stopped")


async def run_overdue_alerts(
    sessions: Sessions,
    *,
    grace_seconds: float = DEFAULT_OVERDUE_GRACE_SECONDS,
    every_seconds: float = DEFAULT_ALERT_EVERY_SECONDS,
    stop: asyncio.Event,
) -> None:
    """Only the alert half of ``run_scheduler``. With the Service Bus carrier nothing polls the
    table, but a timer that never arrived (the listener is down, its message dead-lettered) must
    still be seen: a row ``scheduled`` well past its due time is logged as a warning."""
    log.info("overdue_alerts_started", every_seconds=every_seconds)
    while not stop.is_set():
        try:
            await alert_overdue(sessions, grace_seconds)
        except Exception:
            log.exception("overdue_alert_failed")  # the database is unreachable, most likely
        try:
            await asyncio.wait_for(stop.wait(), every_seconds)
        except TimeoutError:
            pass
    log.info("overdue_alerts_stopped")
