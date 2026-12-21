"""Claiming an onboarding: the row lock that serializes the controller.

Decision (design page, Open questions, closed B01 and B02): one evaluation per onboarding at a
time, by a row lock on ``runtime.onboarding_case`` held for the transaction of that evaluation.

* ``FOR NO KEY UPDATE``, not ``FOR UPDATE``. A plain ``FOR UPDATE`` conflicts with the key-share
  lock that inserting a child row (an inbox row, an external ref) takes through its foreign key,
  so the listener would wait for a running evaluation. ``NO KEY UPDATE`` still excludes every other
  evaluator and leaves the listener alone.
* ``SKIP LOCKED``. A worker never waits for an onboarding another worker has: it takes another one
  or finds nothing. Nothing queues behind a busy onboarding.
* **The onboarding is claimed, not the inbox row.** A worker that held an inbox row and then waited
  for its onboarding would block the row for nobody's benefit. Claiming the onboarding also gives
  per-onboarding order: its new events are read inside the lock, oldest first.
* The lock is transaction scoped. It is released by the commit, the rollback or a crash, never by
  code that can forget. The caller keeps the transaction open for one evaluation: load the
  snapshot and state, call the controller (pure, no I/O), write the Decision, commit. Sending the
  actions is the executor's job, later, from the outbox, so the lock is held for milliseconds.

Any trigger can call this: a NOTIFY wake-up, a scheduled sweep, an HTTP call. The lock is in the
database, so they all exclude each other.
"""

from __future__ import annotations

import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.channels import INBOX_CHANNEL
from app.errors import MAX_OUTAGE_RETRY_SECONDS, OUTAGE_RETRY_SECONDS

# An onboarding is due when it has an event the controller has not seen. Nothing here looks at
# ``next_wake_up``: time does not make an onboarding due by itself (there is no poller). A
# scheduled event is delivered as an event (runtime/scheduled.py), and that makes it due.
# A finished onboarding (cancelled, complete) may still get an event: the controller reads it and
# marks it processed.
#
# An event whose last failure was an OUTAGE of a service (``last_error`` ends in
# "(outage N since ...)", written by ``inbox.record_outage``) waits before it is due again: 30 s,
# doubling for each outage in a row, at most 10 minutes, counted from ``updated_at`` (the time of
# that failure). There is no column for it: the note and ``updated_at`` are the back-off. An
# onboarding is due if ANY of its new events is not waiting.
# The back-off applies to ``claim_next`` (the scan) only. ``claim(case_uid)``, used by a trigger
# that names the onboarding (a NOTIFY for a fresh event), ignores it on purpose: a fresh trigger
# re-evaluates the events at once. Such a re-evaluation that fails by outage counts one more
# deferral, so the one-hour give-up (``errors.OUTAGE_GIVE_UP_SECONDS``, measured in time, not in
# counts) is unaffected, but the count (and so the wait) can grow faster than the schedule says.
_OUTAGE_NOTE_SQL = r"' \(outage [0-9]+( since [^)]*)?\)$'"
_OUTAGE_COUNT_SQL = r"' \(outage ([0-9]+)( since [^)]*)?\)$'"
_DUE = rf"""
    EXISTS (SELECT 1 FROM runtime.event_inbox i
            WHERE i.onboarding_case_uid = c.uid AND i.status = 'new'
              AND NOT (COALESCE(i.last_error ~ {_OUTAGE_NOTE_SQL}, false)
                AND i.updated_at + make_interval(secs => LEAST(
                      {OUTAGE_RETRY_SECONDS} * power(2, LEAST(GREATEST(CAST(
                        substring(i.last_error from {_OUTAGE_COUNT_SQL}) AS integer) - 1, 0), 20)),
                      {MAX_OUTAGE_RETRY_SECONDS})) > now()))
"""

# The oldest event waiting, so a busy onboarding does not starve a quiet one.
_WAITING_SINCE = """
    (SELECT min(i.received_at) FROM runtime.event_inbox i
     WHERE i.onboarding_case_uid = c.uid AND i.status = 'new')
"""


@dataclass(frozen=True)
class PendingEvent:
    inbox_uid: uuid.UUID
    event_type: str
    received_at: datetime
    attempts: int
    envelope: dict[str, Any]
    last_error: str | None = None  # the outage note of its last failure, if any


async def claim_next(session: AsyncSession, exclude: Sequence[uuid.UUID] = ()) -> uuid.UUID | None:
    """Lock the onboarding that has waited longest and is not locked by anyone, or None.

    The lock lasts until the session's transaction ends. Returns None when there is nothing due, or
    everything due is being evaluated by another worker. ``exclude`` lists onboardings to pass over:
    a scan uses it so that one that was just tried (and failed, or is still due) is not claimed
    again in the same scan.
    """
    return (
        await session.execute(
            text(
                f"SELECT c.uid FROM runtime.onboarding_case c WHERE {_DUE} "
                "AND c.uid <> ALL(CAST(:ex AS uuid[])) "
                f"ORDER BY {_WAITING_SINCE}, c.uid LIMIT 1 "
                "FOR NO KEY UPDATE OF c SKIP LOCKED"
            ),
            {"ex": list(exclude)},
        )
    ).scalar_one_or_none()


async def claim(session: AsyncSession, case_uid: uuid.UUID) -> bool:
    """Lock this onboarding, for a trigger that names it. False if it is not there or is busy.

    Busy is not an error: whoever holds it reads the pending events inside its lock. If an event
    arrived after it read them, the holder calls ``notify_pending`` when it is done, so the event
    is not left waiting for the next sweep.
    """
    found = await session.execute(
        text(
            "SELECT c.uid FROM runtime.onboarding_case c WHERE c.uid = :u "
            "FOR NO KEY UPDATE OF c SKIP LOCKED"
        ),
        {"u": case_uid},
    )
    return found.scalar_one_or_none() is not None


async def pending_events(session: AsyncSession, case_uid: uuid.UUID) -> list[PendingEvent]:
    """The onboarding's events the controller has not seen, oldest first. Call inside the lock."""
    rows = await session.execute(
        text(
            "SELECT uid, event_type, received_at, attempts, payload, last_error "
            "FROM runtime.event_inbox "
            "WHERE onboarding_case_uid = :u AND status = 'new' ORDER BY received_at, uid"
        ),
        {"u": case_uid},
    )
    return [PendingEvent(r[0], r[1], r[2], r[3], r[4] or {}, r[5]) for r in rows]


async def notify_pending(session: AsyncSession, case_uid: uuid.UUID) -> bool:
    """Wake a worker again if events are still waiting. Call after the evaluation's writes.

    Sent on the same channel the listener uses, with the onboarding as the message. Delivered at
    commit. Returns whether anything was waiting.
    """
    waiting = (
        await session.execute(
            text(
                "SELECT EXISTS (SELECT 1 FROM runtime.event_inbox "
                "WHERE onboarding_case_uid = :u AND status = 'new')"
            ),
            {"u": case_uid},
        )
    ).scalar_one()
    if waiting:
        await session.execute(
            text("SELECT pg_notify(:c, :u)"), {"c": INBOX_CHANNEL, "u": f"case:{case_uid}"}
        )
    return bool(waiting)
