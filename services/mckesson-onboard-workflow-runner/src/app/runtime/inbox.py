"""The inbox scan: hands each onboarding with a new event to a handler (the evaluation).

The loop that used to call it (``run_consumer``) was removed; Temporal triggers an
evaluation through ``evaluate_case``. ``scan_inbox`` stays as a one-shot driver for tests and
operations.

How the controller is triggered (design page, Open questions B01, B02, B03):

1. The API stores an event and sends a signal (``pg_notify``, see ``channels.py``).
2. ``InboxSignal`` turns the signal into a flag; the bridge (``temporal/bridge.py``) wakes the
   case's workflow on it, or on a timer if no signal came (the signal is a hint and can be lost,
   so the timer is what guarantees an event is found).
3. ``scan_inbox`` **scans the table**: it claims one due onboarding at a time (the row lock of
   ``claim.py``), reads its new events, calls the handler, and commits. It repeats until nothing
   is due. Each onboarding is tried once per scan.

The handler is the evaluation: load the snapshot and the state, call the controller, write the
Decision. It is passed in because it is not written yet (it needs the snapshot models of
``workflow_engine``). Its contract, which the scanner checks:

* it works in the session it is given, which holds the lock, and does **not** commit;
* it marks every event it was given as processed (or ignored, or failed);
* if it raises, or leaves an event ``new``, everything it wrote is rolled back, the failure is
  recorded, and the next scan tries again, up to the ``inbox_max_attempts`` parameter
  (a parameter of the configurator-service, read when an event fails) times for an event. After
  that the event is ``failed``, which is for a person (no scan picks it up).
* the exception is an outage of the user-service or the configurator-service (``is_outage``):
  nothing is wrong with the event, so the attempt is NOT counted; the event stays ``new`` and the
  next scan after a wait that doubles (30 s up to 10 minutes, see ``claim``) tries again. The
  failure being recorded never stops the scan. Only a transient outage counts (unreachable, timeout,
  502/503/504), and only for ``OUTAGE_GIVE_UP_SECONDS`` from the FIRST outage of the run (kept in
  ``last_error``): after that it is an ordinary attempt, so it ends in ``failed``. Any other failure
  overwrites ``last_error`` with the plain error type, so the count (and the wait) start again.

Nothing here logs an event or a value: ids, counts and exception types only (ADR-0005).
"""

from __future__ import annotations

import time
import uuid
from collections.abc import Awaitable, Callable
from contextlib import AsyncExitStack
from dataclasses import dataclass, field
from datetime import datetime

from mckesson_logging import get_logger, log_context
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.errors import OUTAGE_GIVE_UP_SECONDS, is_outage, next_outage_note
from app.repository.intake import SYSTEM
from app.repository.parameters import whole_number
from app.runtime.claim import PendingEvent, claim, claim_next, notify_pending, pending_events

log = get_logger(__name__)

# A handler: (session holding the lock, onboarding, its new events oldest first) -> None.
Handler = Callable[[AsyncSession, uuid.UUID, list[PendingEvent]], Awaitable[None]]
Sessions = async_sessionmaker[AsyncSession]

# Used only if the configurator-service has no usable inbox_max_attempts parameter.
DEFAULT_MAX_ATTEMPTS = 5


class HandlerLeftWork(Exception):
    """The handler returned but left an event new, or the wake-up due: a bug, run as a failure."""


@dataclass
class ScanResult:
    cases: int = 0
    events: int = 0
    failed: list[uuid.UUID] = field(default_factory=list)


async def unfinished(session: AsyncSession, event_uids: list[uuid.UUID]) -> bool:
    """True if the handler left an event it was given as new."""
    if not event_uids:
        return False
    return bool(
        (
            await session.execute(
                text(
                    "SELECT EXISTS (SELECT 1 FROM runtime.event_inbox "
                    "WHERE uid = ANY(:u) AND status = 'new')"
                ),
                {"u": event_uids},
            )
        ).scalar_one()
    )


async def record_failure(
    sessions: Sessions,
    case_uid: uuid.UUID,
    event_uids: list[uuid.UUID],
    error_type: str,
    notes: dict[uuid.UUID, str] | None = None,
) -> int:
    """Count the failed attempt on each event, and fail the ones that are out of attempts.

    ``notes`` gives an event its own ``last_error`` (the outage note that keeps ITS first outage);
    an event not in it gets ``error_type``.

    Done in a new transaction, after the handler's was rolled back and the lock released. Returns
    how many events became ``failed``.
    """
    async with sessions() as session:
        gave_up = 0
        if event_uids:
            # recorded even when the configurator-service is down: the default limit applies
            max_attempts = await whole_number(
                session,
                "inbox_max_attempts",
                case_uid,
                DEFAULT_MAX_ATTEMPTS,
                default_when_unavailable=True,
            )
            for event_uid in event_uids:
                result = await session.execute(
                    text(
                        "UPDATE runtime.event_inbox SET attempts = attempts + 1, last_error = :e, "
                        "status = CASE WHEN attempts + 1 >= :m THEN 'failed' ELSE status END, "
                        "updated_by = :sys WHERE uid = :u AND status = 'new' "
                        "RETURNING status"
                    ),
                    {
                        "e": (notes or {}).get(event_uid, error_type),
                        "m": max_attempts,
                        "u": event_uid,
                        "sys": SYSTEM,
                    },
                )
                gave_up += sum(1 for row in result if row[0] == "failed")
        await session.commit()
        return gave_up


async def record_outage(
    sessions: Sessions, events: list[PendingEvent], error_type: str, now: datetime | None = None
) -> None:
    """Show why the events wait WITHOUT counting an attempt: a service the evaluation needs was
    down, nothing is wrong with the events. Each event keeps its count and the time of its first
    outage in ``last_error`` (see ``errors``); ``updated_at`` is the time of this failure, which
    the claim uses for the wait."""
    if not events:
        return
    async with sessions() as session:
        for event in events:
            note, _, _ = next_outage_note(error_type, event.last_error, now)
            await session.execute(
                text(
                    "UPDATE runtime.event_inbox SET last_error = :e, updated_at = now(), "
                    "updated_by = :sys WHERE uid = :u AND status = 'new'"
                ),
                {"e": note, "sys": SYSTEM, "u": event.inbox_uid},
            )
        await session.commit()


def worst_outage(
    events: list[PendingEvent], error_type: str, now: datetime | None = None
) -> tuple[str, float]:
    """The ``last_error`` note and the age (seconds since the FIRST outage of the run) of the event
    that has been failing longest. An event with no outage yet is at age 0: one that waited long
    is not out of time at its first blip."""
    worst = max(
        (next_outage_note(error_type, e.last_error, now) for e in events),
        key=lambda found: found[2],
        default=(error_type, 0, 0.0),
    )
    return worst[0], worst[2]


def _gave_up_outcome(gave_up: int, event_uids: list[uuid.UUID]) -> str:
    """``failure`` when an event ran out of attempts; ``retry`` when events were recorded and
    will be tried again; ``skipped`` when there were no events: nothing recorded or retried."""
    if gave_up:
        return "failure"
    return "retry" if event_uids else "skipped"


async def scan_inbox(sessions: Sessions, handler: Handler, limit: int | None = None) -> ScanResult:
    """Scan the inbox: evaluate every due onboarding once, then return.

    The handler runs with the onboarding's claim lock held and reads the workflow definition from
    the configurator-service and names from the user-service (see ``DecisionWriter``). The lock
    cannot be taken after those reads, because which onboarding to read for is known only once it is
    claimed; the answers are cached, so a call is made only on a cold cache, bounded by the client
    timeout, and the lock blocks that one onboarding only.

    ``limit`` stops after that many onboardings (for tests and for fairness between scans).
    """
    result = ScanResult()
    tried: list[uuid.UUID] = []
    while limit is None or len(tried) < limit:
        began = time.monotonic()
        async with sessions() as session, AsyncExitStack() as scope:
            case_uid = await claim_next(session, exclude=tried)
            if case_uid is None:
                return result
            tried.append(case_uid)
            scope.enter_context(log_context(onboarding_id=str(case_uid)))
            events = await pending_events(session, case_uid)
            event_uids = [e.inbox_uid for e in events]
            try:
                await handler(session, case_uid, events)
                if await unfinished(session, event_uids):
                    raise HandlerLeftWork
                await notify_pending(session, case_uid)  # an event may have come while it ran
                await session.commit()
            except Exception as exc:
                await session.rollback()
                result.failed.append(case_uid)
                reason = type(exc).__name__  # a failure that is not an outage ends the run
                notes: dict[uuid.UUID, str] | None = None
                outage_gave_up_age: int | None = None
                if is_outage(exc):
                    # from the FIRST outage of the run (in the events' ``last_error``), not from
                    # the arrival of the events: one that waited long is not out of time at its
                    # first blip
                    note, age = worst_outage(events, type(exc).__name__)
                    if age < OUTAGE_GIVE_UP_SECONDS:
                        # a service the evaluation needs was down: not an attempt, tried again by
                        # a later scan after a wait that doubles (``claim``)
                        log.warning(
                            "onboarding_evaluation_deferred",
                            category="job",
                            outcome="retry",
                            onboarding_case_uid=str(case_uid),
                            events=len(events),
                            error_type=type(exc).__name__,
                            outage_age_seconds=round(age),
                        )
                        try:
                            await record_outage(sessions, events, type(exc).__name__)
                        except Exception:
                            log.exception(
                                "inbox_outage_record_failed", onboarding_case_uid=str(case_uid)
                            )
                        continue
                    outage_gave_up_age = round(age)  # logged once the attempt is counted
                    reason = note
                    # each event keeps ITS OWN first outage (a fresh event batched with an old one
                    # does not inherit the old one's time and count): the next outage counts too
                    notes = {
                        e.inbox_uid: next_outage_note(type(exc).__name__, e.last_error)[0]
                        for e in events
                    }
                try:
                    gave_up = await record_failure(sessions, case_uid, event_uids, reason, notes)
                except Exception:
                    # recording must never abort the scan of the other onboardings
                    log.exception("inbox_failure_record_failed", onboarding_case_uid=str(case_uid))
                    gave_up = 0
                if outage_gave_up_age is not None:
                    # counted as an attempt from now on: ERROR only when an event ran out of
                    # attempts, else it is tried again
                    (log.error if gave_up else log.warning)(
                        "inbox_outage_gave_up",
                        category="job",
                        outcome=_gave_up_outcome(gave_up, event_uids),
                        onboarding_case_uid=str(case_uid),
                        events=len(events),
                        outage_age_seconds=outage_gave_up_age,
                    )
                # events that will be tried again: WARNING (retry); out of attempts: ERROR
                (log.error if gave_up else log.warning)(
                    "onboarding_evaluation_failed",
                    category="job",
                    outcome=_gave_up_outcome(gave_up, event_uids),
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
                category="job",
                outcome="success",
                onboarding_case_uid=str(case_uid),
                events=len(events),
                duration_ms=round((time.monotonic() - began) * 1000, 2),
            )
    return result


async def evaluate_case(sessions: Sessions, case_uid: uuid.UUID, handler: Handler) -> int | None:
    """Evaluate one named onboarding, the way ``scan_inbox`` does for each one it claims.

    For the Temporal ``evaluate_and_apply`` activity. Returns how many events the evaluation
    processed, or None if another evaluation holds the onboarding (the caller tries again). A
    failure is recorded on the events (same attempts rule) and raised again."""
    began = time.monotonic()
    async with sessions() as session:
        if not await claim(session, case_uid):
            return None
        events = await pending_events(session, case_uid)
        event_uids = [e.inbox_uid for e in events]
        try:
            await handler(session, case_uid, events)
            if await unfinished(session, event_uids):
                raise HandlerLeftWork
            await session.commit()
        except Exception as exc:
            await session.rollback()
            gave_up = await record_failure(sessions, case_uid, event_uids, type(exc).__name__)
            # events that will be tried again: WARNING (retry); out of attempts: ERROR
            (log.error if gave_up else log.warning)(
                "onboarding_evaluation_failed",
                category="job",
                outcome="failure" if gave_up else "retry",
                onboarding_case_uid=str(case_uid),
                events=len(events),
                error_type=type(exc).__name__,
                events_failed_for_good=gave_up,
                exc_info=not isinstance(exc, HandlerLeftWork),
            )
            raise
    log.info(
        "onboarding_evaluated",
        category="job",
        outcome="success",
        onboarding_case_uid=str(case_uid),
        events=len(events),
        duration_ms=round((time.monotonic() - began) * 1000, 2),
    )
    return len(events)
