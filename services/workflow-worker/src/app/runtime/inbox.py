"""The consumer: scans the inbox table when it is signalled, and hands each onboarding to a handler.

How the controller is triggered (design page, Open questions B01, B02, B03):

1. The API stores an event and sends a signal (``pg_notify``, see ``channels.py``).
2. ``InboxSignal`` turns the signal into a flag. ``run_consumer`` wakes on it, or on a timer if no
   signal came (the signal is a hint and can be lost, so the timer is what guarantees an event is
   found).
3. ``scan_inbox`` **scans the table**: it claims one due onboarding at a time (the row lock of
   ``claim.py``), reads its new events, calls the handler, and commits. It repeats until nothing
   is due. Each onboarding is tried once per scan.

The handler is the evaluation: load the snapshot and the state, call the controller, write the
Decision. It is passed in because it is not written yet (it needs the snapshot models of
``wf_engine``). Its contract, which the scanner checks:

* it works in the session it is given, which holds the lock, and does **not** commit;
* it marks every event it was given as processed (or ignored, or failed), and moves
  ``next_wake_up`` past now if the onboarding was woken by its timer;
* if it raises, or leaves an event ``new``, or leaves the wake-up due, everything it wrote is rolled
  back, the failure is recorded, and the next scan tries again, up to the ``inbox_max_attempts``
  parameter (``config.config_parameter``, read when an event fails) times for an event. After that
  the event is ``failed``, which is for a person (no scan picks it up).

Nothing here logs an event or a value: ids, counts and exception types only (ADR-0005).
"""

from __future__ import annotations

import asyncio
import time
import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field

from onboard_logging import get_logger
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.repository.intake import SYSTEM
from app.repository.parameters import whole_number
from app.runtime.claim import PendingEvent, claim_next, notify_pending, pending_events
from app.runtime.inbox_signal import InboxSignal

log = get_logger(__name__)

# A handler: (session holding the lock, onboarding, its new events oldest first) -> None.
Handler = Callable[[AsyncSession, uuid.UUID, list[PendingEvent]], Awaitable[None]]
Sessions = async_sessionmaker[AsyncSession]

# An onboarding woken by its timer whose evaluation failed is not tried again at once: its wake-up
# is moved this far on, or every scan would hit the same failure.
RETRY_WAKE_DELAY = "5 minutes"

# Used only if config.config_parameter has no usable inbox_max_attempts.
DEFAULT_MAX_ATTEMPTS = 5


class HandlerLeftWork(Exception):
    """The handler returned but left an event new, or the wake-up due: a bug, run as a failure."""


@dataclass
class ScanResult:
    cases: int = 0
    events: int = 0
    failed: list[uuid.UUID] = field(default_factory=list)


async def _unfinished(
    session: AsyncSession, case_uid: uuid.UUID, event_uids: list[uuid.UUID], woken: bool
) -> bool:
    """True if the handler left an event it was given as new, or the wake-up still due."""
    if event_uids:
        still_new = (
            await session.execute(
                text(
                    "SELECT EXISTS (SELECT 1 FROM runtime.event_inbox "
                    "WHERE uid = ANY(:u) AND status = 'new')"
                ),
                {"u": event_uids},
            )
        ).scalar_one()
        if still_new:
            return True
    if woken:
        return bool(
            (
                await session.execute(
                    text(
                        "SELECT next_wake_up <= now() AND status NOT IN ('cancelled', 'complete') "
                        "FROM runtime.onboarding_case WHERE uid = :c"
                    ),
                    {"c": case_uid},
                )
            ).scalar_one()
        )
    return False


async def _was_woken_by_timer(session: AsyncSession, case_uid: uuid.UUID) -> bool:
    return bool(
        (
            await session.execute(
                text(
                    "SELECT coalesce(next_wake_up <= now() AND status NOT IN ('cancelled', "
                    "'complete'), false) FROM runtime.onboarding_case WHERE uid = :c"
                ),
                {"c": case_uid},
            )
        ).scalar_one()
    )


async def _record_failure(
    sessions: Sessions,
    case_uid: uuid.UUID,
    event_uids: list[uuid.UUID],
    error_type: str,
) -> int:
    """Count the failed attempt on each event, and fail the ones that are out of attempts.

    Done in a new transaction, after the handler's was rolled back and the lock released. Returns
    how many events became ``failed``.
    """
    async with sessions() as session:
        gave_up = 0
        if event_uids:
            max_attempts = await whole_number(
                session, "inbox_max_attempts", case_uid, DEFAULT_MAX_ATTEMPTS
            )
            result = await session.execute(
                text(
                    "UPDATE runtime.event_inbox SET attempts = attempts + 1, last_error = :e, "
                    "status = CASE WHEN attempts + 1 >= :m THEN 'failed' ELSE status END, "
                    "updated_by = :sys WHERE uid = ANY(:u) AND status = 'new' "
                    "RETURNING status"
                ),
                {"e": error_type, "m": max_attempts, "u": event_uids, "sys": SYSTEM},
            )
            gave_up = sum(1 for row in result if row[0] == "failed")
        else:
            await session.execute(
                text(
                    "UPDATE runtime.onboarding_case SET "
                    f"next_wake_up = now() + interval '{RETRY_WAKE_DELAY}', updated_by = :sys "
                    "WHERE uid = :c AND next_wake_up <= now()"
                ),
                {"c": case_uid, "sys": SYSTEM},
            )
        await session.commit()
        return gave_up


async def scan_inbox(sessions: Sessions, handler: Handler, limit: int | None = None) -> ScanResult:
    """Scan the inbox: evaluate every due onboarding once, then return.

    ``limit`` stops after that many onboardings (for tests and for fairness between scans).
    """
    result = ScanResult()
    tried: list[uuid.UUID] = []
    while limit is None or len(tried) < limit:
        began = time.monotonic()
        async with sessions() as session:
            case_uid = await claim_next(session, exclude=tried)
            if case_uid is None:
                return result
            tried.append(case_uid)
            events = await pending_events(session, case_uid)
            event_uids = [e.inbox_uid for e in events]
            woken = await _was_woken_by_timer(session, case_uid)
            try:
                await handler(session, case_uid, events)
                if await _unfinished(session, case_uid, event_uids, woken):
                    raise HandlerLeftWork
                await notify_pending(session, case_uid)  # an event may have come while it ran
                await session.commit()
            except Exception as exc:
                await session.rollback()
                gave_up = await _record_failure(sessions, case_uid, event_uids, type(exc).__name__)
                result.failed.append(case_uid)
                log.error(
                    "onboarding_evaluation_failed",
                    onboarding_case_uid=str(case_uid),
                    events=len(events),
                    error_type=type(exc).__name__,
                    events_failed_for_good=gave_up,
                    exc_info=not isinstance(exc, HandlerLeftWork),
                )
                continue
        result.cases += 1
        result.events += len(events)
        log.info(
            "onboarding_evaluated",
            onboarding_case_uid=str(case_uid),
            events=len(events),
            woken_by_timer=woken,
            duration_ms=round((time.monotonic() - began) * 1000, 2),
        )
    return result


async def run_consumer(
    signal: InboxSignal,
    sessions: Sessions,
    handler: Handler,
    *,
    fallback_seconds: float,
    stop: asyncio.Event,
) -> None:
    """Scan, then wait for a signal (or the fallback timer), until ``stop`` is set.

    The first scan runs at once, so events stored while the service was down are found.
    """
    log.info("inbox_consumer_started", fallback_seconds=fallback_seconds)
    reason = "start"
    while not stop.is_set():
        began = time.monotonic()
        try:
            result = await scan_inbox(sessions, handler)
        except Exception:
            # the scan itself (not a handler) failed: the database is unreachable, most likely
            log.exception("inbox_scan_failed")
        else:
            (log.info if result.cases or result.failed else log.debug)(
                "inbox_scanned",
                reason=reason,
                cases=result.cases,
                events=result.events,
                failed=len(result.failed),
                duration_ms=round((time.monotonic() - began) * 1000, 2),
            )
        signalled = await signal.wait(fallback_seconds)
        reason = "signal" if signalled else "timer"
    log.info("inbox_consumer_stopped")
