"""POST /timer-events: the door of the timer-listener (review of PR 83, items 1 and 3).

The listener turns each due Service Bus message into a call here. Unlike ``POST /events`` this door
delivers **only a timer the runner recorded**: a ``runtime.scheduled_event`` row with this key,
this case and this event type. Anything else is a 409 (``timer_not_recorded``) and nothing is
stored, for two reasons:

* the runner publishes the message before the executor commits the row, so a timer that is due
  right away can arrive first. The listener sees the 409 and tries again later, by when the row is
  visible;
* whoever can write to the queue (or holds the listener's key) cannot make the runner raise an
  event nobody scheduled: the key opens this route and no other.

A cancelled timer is answered and not stored (200 ``ignored``); a repeat is a 200 duplicate. The
event itself goes in through the same ``accept_event`` as every other event.
"""

from __future__ import annotations

from typing import Annotated

from authz_core import trusted_service_for
from fastapi import APIRouter, Depends, Request, Response
from mckesson_logging import get_logger
from sqlalchemy.ext.asyncio import AsyncSession

from app.callers import TIMER_LISTENER
from app.db import get_session
from app.errors import ApiError
from app.repository.intake import IntakeRepository
from app.runtime.intake import accept_event
from app.schemas import EventAccepted, EventIn, Subject, TimerEventIn

log = get_logger(__name__)
router = APIRouter(tags=["events"])


@router.post(
    "/timer-events",
    response_model=EventAccepted,
    status_code=202,
    responses={200: {"model": EventAccepted, "description": "Already delivered, or cancelled"}},
)
@trusted_service_for(TIMER_LISTENER)
async def post_timer_event(
    body: TimerEventIn,
    request: Request,
    response: Response,
    session: Annotated[AsyncSession, Depends(get_session)],
) -> EventAccepted:
    """Deliver a recorded timer. 202: delivered. 200: delivered before, or cancelled (``ignored``).
    409 ``timer_not_recorded``: no such timer is recorded (yet): the listener tries again."""
    repo = IntakeRepository(session)
    if not await repo.timer_is_recorded(body.dedupe_key, body.event_type, body.onboarding_id):
        log.warning(
            "timer_not_recorded",
            event_type=body.event_type,
            onboarding_id=str(body.onboarding_id),
        )
        raise ApiError(409, "timer_not_recorded", "No such timer is recorded")
    accepted = await accept_event(
        repo,
        EventIn(
            event_type=body.event_type,
            dedupe_key=body.dedupe_key,
            subject=Subject(onboarding_id=body.onboarding_id),
        ),
        request.app.state.action_factory,
        caller_kind="system",
    )
    if accepted.ignored or accepted.duplicate:
        response.status_code = 200
    if accepted.ignored:
        return EventAccepted(
            inbox_uid=None, status="ignored", onboarding_case_uid=None, started=False
        )
    return EventAccepted(
        inbox_uid=accepted.inbox_uid,
        status="duplicate" if accepted.duplicate else "accepted",
        onboarding_case_uid=accepted.onboarding_case_uid,
        started=accepted.started,
        tenant_uid=accepted.tenant_uid,
    )
