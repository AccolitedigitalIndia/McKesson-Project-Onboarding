"""POST /invitation-bounces: an invitation email bounced; tell every case that waits on it.

The customer BFF receives Okta's bounce, finds the person by address and records it on the user,
then calls this with the user's id. A bounce is about an address, not about a case, so the runner
finds the cases (``IntakeRepository.cases_awaiting_invitation``: the person is the primary contact,
the invitation step is started) and gives each one ``okta.invitation.bounced`` through the event
door's own ``accept_event``. The workflow decides what follows (a task for the team lead).

Each case has its own dedupe key (the source's event id and the case), so one bounce reaches two
cases and a repeat of the same bounce changes nothing. A bounce older than the current run of the
invitation step (a late hook for an address that was corrected and invited again) is ignored. Only
the ``bff-customer`` caller may call it, with a key of its own that opens no other route: a person,
the staff BFF or the event door's key has no business reporting a bounce.
Nothing here logs an address or a name: ids and counts only (ADR-0005).
"""

from __future__ import annotations

import time
from typing import Annotated

from authz_core import trusted_service_for
from fastapi import APIRouter, Depends, Request
from mckesson_logging import get_logger
from sqlalchemy.ext.asyncio import AsyncSession

from app.callers import BFF_CUSTOMER
from app.db import get_session
from app.repository.intake import IntakeRepository
from app.runtime.intake import accept_event
from app.schemas import EventIn, InvitationBounceIn, InvitationBounceOut, Subject

log = get_logger(__name__)
router = APIRouter(tags=["events"])

INVITATION_BOUNCED_EVENT = "okta.invitation.bounced"


@router.post("/invitation-bounces", response_model=InvitationBounceOut)
@trusted_service_for(BFF_CUSTOMER)
async def post_invitation_bounce(
    body: InvitationBounceIn,
    request: Request,
    session: Annotated[AsyncSession, Depends(get_session)],
) -> InvitationBounceOut:
    """Send ``okta.invitation.bounced`` to every case that waits on this person's invitation.
    200 with the cases (none: the bounce is not about any case that is waiting, so nothing is
    stored). Repeating a bounce is safe: each case's key is the same, so it is counted once."""
    began = time.monotonic()
    repo = IntakeRepository(session)
    cases = await repo.cases_awaiting_invitation(body.user_uid, body.occurred_at)
    new = 0
    for case_uid in cases:
        accepted = await accept_event(
            repo,
            EventIn(
                event_type=INVITATION_BOUNCED_EVENT,
                dedupe_key=f"{body.okta_event_id}:{case_uid}",
                occurred_at=body.occurred_at,
                subject=Subject(onboarding_id=case_uid),
            ),
            request.app.state.action_factory,
            commit=False,
            description="Invitation email bounced",
        )
        new += 0 if accepted.duplicate else 1
    await session.commit()
    log.info(
        "invitation_bounce_routed",
        user_uid=str(body.user_uid),
        matched=len(cases),
        new=new,
        duration_ms=round((time.monotonic() - began) * 1000, 2),
    )
    return InvitationBounceOut(case_uids=cases)
