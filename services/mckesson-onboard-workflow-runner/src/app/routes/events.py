"""POST /events: the one door for events, in the canonical format of ``app.schemas.EventIn``."""

from __future__ import annotations

from typing import Annotated

from authz_core import trusted_service_for
from fastapi import APIRouter, Depends, Request, Response
from mckesson_db.access import TenantScope
from mckesson_db.workflow_constants import EventActionType
from mckesson_logging import AccessDenied, get_logger
from sqlalchemy.ext.asyncio import AsyncSession

from app.callers import BFF_INTERNAL, EVENT_SOURCE
from app.db import get_session
from app.deps import event_scope, intake_slot, needs_any
from app.errors import ApiError
from app.permissions import RUNNER
from app.repository.identifiers import TenantIdRepository
from app.repository.intake import OWNING_TENANT_UID, IntakeRepository, contact_link_refused
from app.runtime.actions import ActionFactory
from app.runtime.intake import Accepted, accept_event
from app.schemas import EventAccepted, EventIn
from app.tenant_code import tenant_code_for

log = get_logger(__name__)
router = APIRouter(tags=["events"])


# the prerequisite actions that make a case: an event type that has one of them starts a case
_CASE_MAKING = frozenset(
    {EventActionType.CREATE_TENANT.value, EventActionType.CREATE_ONBOARDING.value}
)


async def _prerequisite_types(repo: IntakeRepository, body: EventIn) -> set[str]:
    """The prerequisite action types of the event's type (none for an unknown event type: it is
    refused later by ``accept_event``, 422)."""
    definition = await repo.definition(body.event_type)
    if definition is None:
        return set()
    return {a.action_type for a in await repo.prerequisite_actions(definition.uid)}


async def _refuse_taken_name(repo: IntakeRepository, body: EventIn) -> None:
    """A person's start event may not give the customer a name another customer has (case and
    spaces ignored): 409 ``customer_name_taken``, BEFORE ``create_tenant`` has made a tenant. The
    customer itself is not another: the tenant its Salesforce Account names, or the one with the
    event's own code. A system event (Salesforce) is not checked: two real customers can share a
    name."""
    if body.tenant is None:
        return
    name = body.tenant.name.strip()
    if not name:
        return  # a blank name is the schema's problem, not a lookup
    # The answer is cut at 5 rows: any match other than the own tenant is enough to refuse.
    found = await repo.identity.tenants_named(name)
    if not found:
        return
    account = body.tenant.salesforce_account_id
    own = (
        await TenantIdRepository(repo.session).tenant_of("salesforce_account", account)
        if account is not None
        else None
    )
    code = body.tenant.code or (
        tenant_code_for(body.subject.opportunity_id) if body.subject.opportunity_id else None
    )
    if any(t.uid != own and t.code != code for t in found):
        log.warning(
            "customer_name_refused",
            reason="customer_name_taken",
            opportunity_id=body.subject.opportunity_id,
        )
        raise ApiError(409, "customer_name_taken", "A customer with this name already exists")


async def _refuse_existing_contact(repo: IntakeRepository, body: EventIn) -> None:
    """A start event of a person with a limited scope may not add an existing contact to a customer:
    only a system event (Salesforce) or a member of the super tenant may link a contact who already
    has an account to another tenant (the super tenant sees every tenant anyway; the Workflow Test
    Console starts the same hero customer again and again). Refused here,
    BEFORE ``create_tenant`` has made a tenant in the user-service (a rollback does not undo that).
    409 ``contact_exists_elsewhere``; the message names neither the contact nor any other tenant.

    Only a contact that WOULD be linked is refused: one that has tenants, none of them the event's
    tenant (the one the Salesforce Account marker names; no marker yet means a tenant not made yet,
    so every tenant of the contact is another). A contact with no tenant, or one already in the
    event's tenant, passes: that is the retry of an event whose earlier try made the contact."""
    if body.contact is None:
        return
    contact = await repo.identity.find_external_user(body.contact.email)
    if contact is None or not contact.tenant_uids:
        return  # a new contact (made in the event's tenant, which a person's event may do)
    account = body.tenant.salesforce_account_id if body.tenant is not None else None
    tenant_uid = (
        await TenantIdRepository(repo.session).tenant_of("salesforce_account", account)
        if account is not None
        else None
    )
    if tenant_uid is not None and tenant_uid in contact.tenant_uids:
        return
    raise contact_link_refused(
        reason="scoped_person", event_type=body.event_type, user_uid=str(contact.uid)
    )


async def _check_scope(repo: IntakeRepository, body: EventIn, scope: TenantScope) -> None:
    """A person's event about a case is accepted only when their tenants may see the case. 404, the
    answer for a case that does not exist too.

    An event that starts a case has no case yet, but its owner is known BEFORE anything runs: a new
    case is owned by ``OWNING_TENANT_UID`` (Provider Solutions). The caller must be able to see that
    tenant, or the event is refused here, before ``create_tenant`` has made a tenant in the
    user-service or marked a Salesforce account (neither is undone by a rollback)."""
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
        types = await _prerequisite_types(repo, body)
        if _CASE_MAKING & types and not scope.allows(OWNING_TENANT_UID):
            log.info(
                "access_denied",
                category="security",
                outcome="denied",
                reason="start_event_owner_out_of_scope",
                event_type=body.event_type,
            )
            raise ApiError(404, "onboarding_not_found", "No such onboarding")
        if _CASE_MAKING & types:
            await _refuse_taken_name(repo, body)
        # the contact is recorded later, by the S01 step (through the user-service), so the guard
        # runs for any event that starts a case; it returns at once when the event has no contact
        if _CASE_MAKING & types and not scope.everything:
            await _refuse_existing_contact(repo, body)
        return  # no case yet: ``_check_resolved_tenant`` will not keep it for a scoped caller
    owner = await repo.owning_tenant_uid(case.uid)
    if owner is None or not scope.allows(owner):
        log.info(
            "access_denied",
            category="security",
            outcome="denied",
            reason="event_case_out_of_scope",
            event_type=body.event_type,
        )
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
            log.info(
                "access_denied",
                category="security",
                outcome="denied",
                reason="event_subject_unresolved",
                event_type=body.event_type,
            )
            raise ApiError(404, "onboarding_not_found", "No such onboarding")
        return
    if not scope.allows(tenant):
        await repo.session.rollback()
        log.info(
            "access_denied",
            category="security",
            outcome="denied",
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
            log.info(
                "access_denied",
                category="security",
                outcome="denied",
                reason="event_scope_empty",
                event_type=body.event_type,
            )
            raise AccessDenied(reason="event_scope_empty", logged=True)
        await _check_scope(repo, body, scope)
    # Saved only after the tenant the event lands in has been checked against the caller's scope
    # (a start event's owner was checked above, before any action ran)
    accepted = await accept_event(
        repo,
        body,
        factory,
        commit=scope is None,
        caller_kind=(
            "system" if scope is None else "super_tenant" if scope.everything else "scoped_person"
        ),
    )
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
