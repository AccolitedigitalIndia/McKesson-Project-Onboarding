"""POST /events: the one door for events, in the canonical format of ``app.schemas.EventIn``."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Request, Response
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import get_session
from app.errors import ApiError
from app.repository.intake import IntakeRepository
from app.runtime.actions import ActionFactory
from app.runtime.intake import accept_event
from app.schemas import EventAccepted, EventIn

router = APIRouter(tags=["events"])


@router.post(
    "/events",
    response_model=EventAccepted,
    status_code=202,
    responses={200: {"model": EventAccepted, "description": "Already accepted (same dedupe key)"}},
)
async def post_event(
    body: EventIn,
    request: Request,
    response: Response,
    session: Annotated[AsyncSession, Depends(get_session)],
) -> EventAccepted:
    """Accept an event in the canonical format and store it for the workflow controller.

    202: stored (and, for a start event, the onboarding created). 200: the same ``dedupe_key`` was
    accepted before; nothing changed. 409: no published workflow for the customer type. 413: too
    large. 422: the envelope is malformed, the ``event_type`` is unknown, the ``status`` does not
    fit the event type, or a start event lacks its subject, customer type, or has bad ``values``.
    """
    limit: int = request.app.state.max_payload_bytes
    if len(body.model_dump_json()) > limit:
        raise ApiError(413, "payload_too_large", f"The event is larger than {limit} bytes")
    factory: ActionFactory = request.app.state.action_factory
    accepted = await accept_event(IntakeRepository(session), body, factory)
    if accepted.duplicate:
        response.status_code = 200
    return EventAccepted(
        inbox_uid=accepted.inbox_uid,
        status="duplicate" if accepted.duplicate else "accepted",
        onboarding_case_uid=accepted.onboarding_case_uid,
        started=accepted.started,
        tenant_uid=accepted.tenant_uid,
    )
