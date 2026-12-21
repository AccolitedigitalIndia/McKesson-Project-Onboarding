"""POST /events: the one door for events, in the canonical format of ``app.schemas.EventIn``."""

from __future__ import annotations

from typing import Annotated

from authz_core import trusted_service_for
from fastapi import APIRouter, Depends, Request, Response
from mckesson_db.access import TenantScope
from mckesson_logging import AccessDenied, get_logger
from sqlalchemy.ext.asyncio import AsyncSession

from app.callers import BFF_INTERNAL, EVENT_SOURCE
from app.db import get_session
from app.deps import event_scope, intake_slot, needs_any
from app.errors import ApiError
from app.permissions import RUNNER
from app.repository.intake import IntakeRepository
from app.runtime.actions import ActionFactory
from app.runtime.intake import Accepted, accept_event
from app.schemas import EventAccepted, EventIn

log = get_logger(__name__)
router = APIRouter(tags=["events"])


async def _check_scope(repo: IntakeRepository, body: EventIn, scope: TenantScope) -> None:
    """A person's event about a case is accepted only when their tenants may see the case. 404, the
    answer for a case that does not exist too. An event that starts a case has no case yet."""
    subject = body.subject
    if subject.onboarding_id is not None:
        case = await repo.case_by_uid(subject.onboarding_id)
    elif subject.opportunity_id is not None:
        case = await repo.case_by_opportunity(subject.opportunity_id)
    elif subject.external_ref is not None:
        case = await repo.case_by_external_ref(subject.external_ref.system, subject.external_ref.id)
    else:
        return
    if case is None:
        return  # no case yet: ``_check_resolved_tenant`` will not keep it for a scoped caller
    owner = await repo.owning_tenant_uid(case.uid)
    if owner is None or not scope.allows(owner):
        log.warning("access_denied", reason="event_case_out_of_scope", event_type=body.event_type)
        raise ApiError(404, "onboarding_not_found", "No such onboarding")


async def _check_resolved_tenant(
    repo: IntakeRepository, accepted: Accepted, body: EventIn, scope: TenantScope
) -> None:
    """The case the event landed in (a start event makes it; a repeat of a dedupe key names the
    first one's) must belong to a tenant the caller may see, or nothing of it is kept: 404, the
    answer for a case that does not exist too."""
    # the internal tenant that works the case (``owning_tenant_uid``): the one a scope is made of
    tenant = (
        await repo.owning_tenant_uid(accepted.onboarding_case_uid)
        if accepted.onboarding_case_uid is not None
        else None
    )
    if tenant is None:
        # No case came of the event: it names a case that does not exist (yet). Stored, it would be
        # attached to whichever case later starts with that opportunity or reference, so a scoped
        # caller may not leave one. Only the super tenant (which sees every case) may, for an
        # event that arrives before its start event.
        if not scope.everything:
            await repo.session.rollback()
            log.warning(
                "access_denied", reason="event_subject_unresolved", event_type=body.event_type
            )
            raise ApiError(404, "onboarding_not_found", "No such onboarding")
        return
    if not scope.allows(tenant):
        await repo.session.rollback()
        log.warning(
            "access_denied",
            reason="event_tenant_out_of_scope",
            event_type=body.event_type,
            duplicate=accepted.duplicate,
        )
        raise ApiError(404, "onboarding_not_found", "No such onboarding")


@router.post(
    "/events",
    dependencies=[Depends(needs_any(*RUNNER))],
    response_model=EventAccepted,
    status_code=202,
    responses={200: {"model": EventAccepted, "description": "Already accepted (same dedupe key)"}},
)
@trusted_service_for(BFF_INTERNAL, EVENT_SOURCE)
async def post_event(
    body: EventIn,
    request: Request,
    response: Response,
    _slot: Annotated[None, Depends(intake_slot)],  # before the session: waiting holds no connection
    session: Annotated[AsyncSession, Depends(get_session)],
    scope: Annotated[TenantScope | None, Depends(event_scope)],
) -> EventAccepted:
    """Accept an event in the canonical format and store it for the workflow controller.

    202: stored (and, for a start event, the onboarding created). 200: the same ``dedupe_key`` was
    accepted before, or the event is a timer that was cancelled (status ``ignored``); nothing
    changed. 409: no published workflow for the customer type. 413: too large. 422: the envelope
    is malformed, the ``event_type`` is unknown, the ``status`` does not fit the event type, or a
    start event lacks its subject, customer type, or has bad ``values``.
    """
    limit: int = request.app.state.max_payload_bytes
    if len(body.model_dump_json()) > limit:
        raise ApiError(413, "payload_too_large", f"The event is larger than {limit} bytes")
    factory: ActionFactory = request.app.state.action_factory
    repo = IntakeRepository(session)
    if scope is not None:  # a person's event, forwarded by a BFF; a system event has no scope
        if not scope.everything and not scope.tenant_uids:
            # no tenants means nothing: never "no filter" (a blank header, a user with no tenants)
            log.warning("access_denied", reason="event_scope_empty", event_type=body.event_type)
            raise AccessDenied(reason="event_scope_empty", logged=True)
        await _check_scope(repo, body, scope)
    # Saved only after the tenant the event lands in has been checked against the caller's scope
    accepted = await accept_event(repo, body, factory, commit=scope is None)
    if accepted.ignored:
        response.status_code = 200
        return EventAccepted(
            inbox_uid=None, status="ignored", onboarding_case_uid=None, started=False
        )
    if scope is not None:
        await _check_resolved_tenant(repo, accepted, body, scope)
        await session.commit()
    if accepted.duplicate:
        response.status_code = 200
    return EventAccepted(
        inbox_uid=accepted.inbox_uid,
        status=(
            "ignored"
            if accepted.ignored_reason
            else "duplicate"
            if accepted.duplicate
            else "accepted"
        ),
        onboarding_case_uid=accepted.onboarding_case_uid,
        started=accepted.started,
        tenant_uid=accepted.tenant_uid,
        reason=accepted.ignored_reason,
    )
