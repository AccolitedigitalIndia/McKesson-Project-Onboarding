"""Waking one onboarding because a timer is due. There is no poller: something calls this.

The controller saves its timers and ``onboarding_case.next_wake_up`` (the earliest pending one) with
every decision, but nothing here watches the clock. When a timer is due, a caller names the
onboarding and ``wake_onboarding`` evaluates it, the same way an event would: it takes the row lock,
reads the new events (there may be none), calls the handler and commits. The controller fires the
timers that are due and does nothing for the ones that are not, so a call that comes early, late or
twice is harmless: a timer fires once (its action key is ``timer:<source>:<kind>:<n>``).

Who calls it is not decided here: ``POST /onboardings/{id}/wake`` (routes/wake.py) is the entry
point, and the Workflow Runner uses it. A scheduler in front of the worker, for example Azure
Service Bus scheduled messages, would call the same route at ``next_wake_up``.
"""

from __future__ import annotations

import uuid

from onboard_logging import get_logger

from app.runtime.claim import claim, notify_pending, pending_events
from app.runtime.inbox import Handler, HandlerLeftWork, Sessions, record_failure, unfinished

log = get_logger(__name__)


async def wake_onboarding(sessions: Sessions, handler: Handler, case_uid: uuid.UUID) -> bool:
    """Evaluate the onboarding now. False if another worker holds it (it is being evaluated, and
    will see what is due); raises if the evaluation fails (nothing it wrote is kept)."""
    async with sessions() as session:
        if not await claim(session, case_uid):
            return False
        events = await pending_events(session, case_uid)
        event_uids = [e.inbox_uid for e in events]
        try:
            await handler(session, case_uid, events)
            if await unfinished(session, event_uids):
                raise HandlerLeftWork
            await notify_pending(session, case_uid)
            await session.commit()
        except Exception as exc:
            await session.rollback()
            await record_failure(sessions, case_uid, event_uids, type(exc).__name__)
            log.error(
                "onboarding_wake_failed",
                onboarding_case_uid=str(case_uid),
                error_type=type(exc).__name__,
            )
            raise
    log.info("onboarding_woken", onboarding_case_uid=str(case_uid), events=len(events))
    return True
