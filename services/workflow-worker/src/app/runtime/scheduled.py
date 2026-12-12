"""Delivering the events that were scheduled for later: they arrive through the event door.

A ``schedule_event`` action saves a ``runtime.scheduled_event`` row
(executor/senders/schedule_event.py).
Delivering one is raising the event: ``accept_event`` records it in the inbox exactly like an event
from an outside system, and the controller then responds to it. Nothing here decides what the event
means, and nothing watches the clock: whatever carries the event at its due time calls
``deliver_due``. (The intended carrier is an Azure Service Bus scheduled message; until it is
connected the Workflow Runner calls this on request.)

An event is delivered once: its ``dedupe_key`` is the inbox dedupe key, and the row is marked
``delivered`` in the same transaction, so a repeat or a second carrier changes nothing. An event
that
arrives after what it was about has ended (a reminder for a step that is done) finds no action that
watches for it: the controller ignores it, so nothing has to be cancelled.
"""

from __future__ import annotations

import uuid
from datetime import datetime

from onboard_logging import get_logger
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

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
