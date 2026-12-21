from __future__ import annotations

import uuid
from datetime import datetime
from typing import Annotated

from audit_core import audited
from authz_core import Caller, get_caller, trusted_service_for
from fastapi import APIRouter, Depends, Query, Response
from mckesson_db.constants import TenantType, UserStatus, UserType
from mckesson_logging import get_logger
from sqlalchemy.exc import IntegrityError

from app.callers import BFF_CUSTOMER, BFF_INTERNAL, INVITATION_SERVICE, WORKFLOW_RUNNER
from app.db import get_session
from app.deps import get_actor_uid, get_user_service
from app.errors import (
    ApiError,
    InactiveDaysRequiredError,
    LastTenantError,
    map_integrity_error,
)
from app.refusals import log_refused
from app.schemas import (
    BouncedInvitationList,
    ContactMembershipOut,
    DisplayNameList,
    InactiveUserReport,
    InvitationBounceCreate,
    OktaDetailsUpdate,
    OktaStatusEventCreate,
    OktaStatusEventResult,
    TenantLinkCreate,
    UserCreate,
    UserList,
    UserOut,
    UserUpdate,
)
from app.service import UserService

log = get_logger(__name__)

router = APIRouter(prefix="/users", tags=["users"])

Service = Annotated[UserService, Depends(get_user_service)]
Actor = Annotated[uuid.UUID | None, Depends(get_actor_uid)]


def not_found() -> ApiError:
    return ApiError(404, "not_found", "User not found")


# MPL-1184: what the audit record of a user holds. A flat list of fields that are not personal data
# (ids, status, flags, the tenant memberships), not the whole `UserOut`: its `addon_info` carries
# the Okta login (the email) and Okta ids, and the audit store can never be edited afterwards. The
# email and the display name are kept as keys only so that a change to them shows in
# `changed_fields`; `AUDIT_REDACT` stores `[redacted]` for their values.
AUDIT_REDACT = ("email", "display_name")


def audit_view(user: object) -> dict[str, object]:
    """The user's audit projection (an ORM user with ``addon_info`` and ``tenant_links`` loaded)."""
    out = UserOut.model_validate(user)
    addon = out.addon_info
    return {
        "uid": out.uid,
        "user_type": out.user_type,
        "status": out.status,
        "email": out.email,
        "display_name": out.display_name,
        "is_primary": addon.is_primary if addon else None,
        "okta_status": addon.okta_status if addon else None,
        "sync_state": addon.sync_state if addon else None,
        "tenant_uids": out.tenant_uids,
    }


async def load_user(service: UserService, uid: uuid.UUID) -> dict[str, object] | None:
    """The user as it is now, for the audit record of a change to it."""
    user = await service.get(uid)
    return None if user is None else audit_view(user)


def load_created_user(result: object) -> dict[str, object]:
    """The user a create route has just made (the route's return value)."""
    return audit_view(result)


# What the workflow runner may do here (ADR-0008): it works on customers only. The runner holds a
# key that opens these routes, so the service, not the runner, keeps it to customer contacts and
# customer tenants: a copied or misused runner key can never make staff, add anyone to an internal
# tenant (the McKesson super tenant sees every tenant's data), or list people it has no case for.
#
# The runner records a contact; it never signs one in. A contact it makes is `pending_approval`
# (the default when it sends no status): an account is activated by the invitation steps, never by
# the runner, so a copied runner key cannot make a contact that can sign in. `is_primary` is not
# limited: a primary that is still `pending_approval` holds no session and no permission.
RUNNER_START_STATUS = UserStatus.PENDING_APPROVAL


def runner_refused(code: str, message: str) -> ApiError:
    log_refused("runner_limit", code)
    return ApiError(422, code, message)


def runner_not_found() -> ApiError:
    """The one answer the runner gets for anything it may not touch: a user that is staff, a
    tenant that does not exist and a tenant that is internal look the same, so a leaked runner key
    cannot tell staff or internal tenants from missing ones."""
    return ApiError(404, "not_found", "Not found")


async def runner_tenant_uid(
    service: UserService,
    tenant_uid: uuid.UUID | None,
    tenant_code: str | None,
    *,
    create: bool,
    actor: uuid.UUID | None,
    name: str | None = None,
) -> uuid.UUID:
    """The tenant a runner call names (uid, or code), 404 `not_found` unless it is a customer
    (external) tenant."""
    if tenant_uid is None:
        assert tenant_code is not None  # the schema guarantees one of the two
        try:
            tenant_uid = await service.tenant_uid_for_code(
                tenant_code, create=create, actor=actor, name=name
            )
        except ApiError as exc:
            if exc.code == "tenant_not_found":
                raise runner_not_found() from None
            raise
    tenant = await service.get_tenant(tenant_uid)
    if tenant is None or tenant.tenant_type != TenantType.EXTERNAL:
        raise runner_not_found()
    return tenant_uid


async def check_runner_create(service: UserService, body: UserCreate) -> UserCreate:
    """The body the runner may send, as it is stored (status filled in), or a refusal."""
    if body.user_type is not UserType.EXTERNAL:
        raise runner_refused(
            "runner_external_only", "The workflow runner may create customer contacts only"
        )
    if body.status is not None and body.status is not RUNNER_START_STATUS:
        raise runner_refused(
            "runner_status_refused",
            "The workflow runner may create a user as pending_approval only",
        )
    await runner_tenant_uid(service, body.tenant_uid, body.tenant_code, create=False, actor=None)
    return body.model_copy(update={"status": RUNNER_START_STATUS})


@router.post("", status_code=201, response_model=UserOut)
@trusted_service_for(INVITATION_SERVICE, WORKFLOW_RUNNER)
@audited(
    entity="user",
    action="create",
    load=load_created_user,
    session=get_session,
    redact_fields=AUDIT_REDACT,
)
async def create_user(
    body: UserCreate,
    service: Service,
    actor: Actor,
    response: Response,
    caller: Annotated[Caller, Depends(get_caller)],
) -> object:
    """Create a user. The invitation-service is unrestricted; the workflow runner may create a
    customer contact (external, `pending_approval` only: its default) in an existing customer
    tenant only: 422 `runner_external_only` or `runner_status_refused`, and 404 `not_found` for a
    tenant that does not exist or is not a customer tenant (one answer for both)."""
    if caller.service_name == WORKFLOW_RUNNER:
        body = await check_runner_create(service, body)
    try:
        user = await service.create(body, actor)
    except IntegrityError as exc:
        raise map_integrity_error(exc) from exc
    response.headers["Location"] = f"/users/{user.uid}"
    return user


@router.post("/invitation-bounces", response_model=UserOut)
@trusted_service_for(BFF_CUSTOMER)
async def record_invitation_bounce(
    body: InvitationBounceCreate, service: Service, actor: Actor
) -> object:
    """Mark the invitation of the external user still `invited` at this email as bounced.

    404 `no_invitation` when no such user exists: the caller logs it and moves on.
    """
    user = await service.record_invitation_bounce(
        str(body.email), body.okta_event_id, body.occurred_at, actor
    )
    if user is None:
        raise ApiError(404, "no_invitation", "No pending invitation for that email")
    return user


@router.get("/invitation-bounces", response_model=BouncedInvitationList)
@trusted_service_for(WORKFLOW_RUNNER)
async def list_invitation_bounces(
    service: Service,
    limit: Annotated[int, Query(ge=1, le=500)] = 200,
    after_at: datetime | None = None,
    after_uid: uuid.UUID | None = None,
) -> object:
    """The customer contacts whose invitation bounce is on record and not cleared, oldest first (the
    workflow runner passes on a bounce its own call missed). Ids and times only, never an address.
    ``after_at`` and ``after_uid`` come together: the last item of the page before."""
    if (after_at is None) != (after_uid is None):
        log_refused("invitation_bounces", "after_incomplete")
        raise ApiError(422, "after_incomplete", "after_at and after_uid are sent together")
    if after_at is not None and after_at.tzinfo is None:
        # compared with a timestamptz column: refuse a time without a zone here, not as a 500
        log_refused("invitation_bounces", "after_naive")
        raise ApiError(
            422,
            "after_naive",
            "after_at needs a time zone (for example 2026-01-01T00:00:00Z)",
        )
    after = (after_at, after_uid) if after_at is not None and after_uid is not None else None
    return {"items": await service.bounced_invitations(limit, after)}


MAX_NAME_LOOKUP = 100


@router.get("/display-names", response_model=DisplayNameList)
@trusted_service_for(WORKFLOW_RUNNER)
async def display_names(
    service: Service, uids: Annotated[str, Query(min_length=1, max_length=MAX_NAME_LOOKUP * 37)]
) -> object:
    """The display name of each user in a comma list of ids (at most 100), nothing else about them:
    the workflow runner shows who a task is given to. An id nobody has is left out."""
    try:
        wanted = [uuid.UUID(part.strip()) for part in uids.split(",") if part.strip()]
    except ValueError:
        log_refused("display_names", "invalid_uids")
        raise ApiError(422, "invalid_uids", "uids must be a comma list of ids") from None
    if len(wanted) > MAX_NAME_LOOKUP:
        log_refused("display_names", "too_many_uids")
        raise ApiError(422, "too_many_uids", f"at most {MAX_NAME_LOOKUP} ids")
    return {
        "items": [{"uid": u, "display_name": n} for u, n in await service.display_names(wanted)]
    }


@router.post("/okta-status-events", response_model=OktaStatusEventResult)
@trusted_service_for(BFF_CUSTOMER)
async def apply_okta_status_event(
    body: OktaStatusEventCreate, service: Service, actor: Actor
) -> object:
    """Apply an Okta lifecycle event (activate, suspend, unsuspend, deactivate, delete, password
    change) to the external user with that Okta id, and keep it in the user's history (MPL344-D1).

    activate and the password change carry ``okta_status``, Okta's status read by the caller: the
    user follows it (STAGED / PROVISIONED -> invited, ACTIVE -> active, SUSPENDED / DEPROVISIONED
    -> disabled). A redelivered event changes nothing (``duplicate``); an event older than one
    already applied is kept as ``superseded``. 404 ``not_found`` when no external user has (or had)
    that Okta id: the caller logs it and moves on.
    """
    result = await service.apply_okta_status_event(
        okta_user_id=body.okta_user_id,
        okta_event_id=body.okta_event_id,
        event_type=body.event_type,
        occurred_at=body.occurred_at,
        okta_status=body.okta_status,
        actor=actor,
    )
    if result.user is None:
        raise ApiError(404, "not_found", "No external user with that Okta id")
    return {
        "outcome": result.outcome,
        "duplicate": result.duplicate,
        "status_before": result.status_before,
        "factors_reset_at": result.factors_reset_at,
        "user": result.user,
    }


@router.post("/okta-status-events/{okta_event_id}/factors-reset", status_code=204)
@trusted_service_for(BFF_CUSTOMER)
async def record_okta_factors_reset(okta_event_id: str, service: Service) -> None:
    """Record that the factor reset of a reactivation (an activate event) has been done, so a
    redelivery of that event does not reset again and wipe a passkey set up since. Repeating it
    changes nothing. 404 ``not_found`` for an unknown event id."""
    if not await service.mark_okta_factors_reset(okta_event_id):
        raise ApiError(404, "not_found", "No Okta event with that id")


@router.get("/inactive", response_model=InactiveUserReport)
@trusted_service_for(BFF_INTERNAL)
async def list_inactive_users(
    service: Service,
    days: Annotated[int | None, Query(ge=1)] = None,
    user_type: UserType | None = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> object:
    """Active users with no sign-in for ``days`` days, for deactivation review.

    ``days`` has no upper limit. Without it the configured window (``INACTIVE_USER_DAYS``) is used;
    with neither, 422 ``days_required``. Read-only: nothing is deactivated here.
    Declared before ``/{uid}`` so "inactive" is not parsed as a uid.
    """
    try:
        return await service.list_inactive(
            days=days, user_type=user_type, limit=limit, offset=offset
        )
    except InactiveDaysRequiredError:
        raise ApiError(
            422,
            "days_required",
            "Pass ?days=N, or set INACTIVE_USER_DAYS for a default window",
        ) from None


@router.get("/{uid}/membership", response_model=ContactMembershipOut)
@trusted_service_for(WORKFLOW_RUNNER)
async def get_contact_membership(uid: uuid.UUID, service: Service) -> object:
    """A customer contact's status, primary flag and tenants (the workflow runner finds the cases
    that wait on their invitation). 404 `not_found` for an unknown uid and for a staff member."""
    found = await service.contact_membership(uid)
    if found is None:
        raise not_found()
    return found


@router.get("/{uid}", response_model=UserOut)
@trusted_service_for(BFF_INTERNAL)
async def get_user(uid: uuid.UUID, service: Service) -> object:
    user = await service.get(uid)
    if user is None:
        raise not_found()
    return user


@router.get("", response_model=UserList)
@trusted_service_for(
    INVITATION_SERVICE, BFF_INTERNAL, WORKFLOW_RUNNER
)  # the staff app lists staff to give roles; the runner finds a contact
async def list_users(
    service: Service,
    caller: Annotated[Caller, Depends(get_caller)],
    tenant_uid: uuid.UUID | None = None,
    user_type: UserType | None = None,
    status: UserStatus | None = None,
    email: Annotated[str | None, Query(max_length=320)] = None,
    q: Annotated[str | None, Query(max_length=100)] = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> object:
    if caller.service_name == BFF_INTERNAL:
        # The staff app lists staff only: whatever it asks, it never gets customer contacts. The
        # proxy sets this too; the service does not rely on its caller to.
        user_type = UserType.INTERNAL
    elif caller.service_name == WORKFLOW_RUNNER:
        # The runner looks for a customer's contact, never for staff, and only inside one tenant or
        # by one exact email (the one-contact-per-email lookup): never a customer-wide listing.
        user_type = UserType.EXTERNAL
        if q is not None:
            raise runner_refused("runner_search_refused", "The workflow runner may not search")
        if tenant_uid is None and not (email or "").strip():
            raise runner_refused(
                "runner_scope_required", "The workflow runner must pass tenant_uid or an email"
            )
    users, total = await service.list_users(
        tenant_uid=tenant_uid,
        user_type=user_type,
        status=status,
        email=email,
        limit=limit,
        offset=offset,
        q=q,
    )
    return {"items": users, "total": total, "limit": limit, "offset": offset}


@router.patch("/{uid}", response_model=UserOut)
@trusted_service_for(BFF_INTERNAL)
@audited(
    entity="user",
    action="update",
    load=load_user,
    session=get_session,
    redact_fields=AUDIT_REDACT,
)
async def update_user(uid: uuid.UUID, body: UserUpdate, service: Service, actor: Actor) -> object:
    changes = body.model_dump(exclude_unset=True)
    try:
        user = await service.update(uid, changes, actor)
    except IntegrityError as exc:
        raise map_integrity_error(exc) from exc
    if user is None:
        raise not_found()
    return user


@router.patch("/{uid}/okta", response_model=UserOut)
@trusted_service_for(INVITATION_SERVICE)
@audited(
    entity="user",
    action="update",
    load=load_user,
    session=get_session,
    redact_fields=AUDIT_REDACT,
)
async def update_okta_details(
    uid: uuid.UUID, body: OktaDetailsUpdate, service: Service, actor: Actor
) -> object:
    """Record the Okta user id / status the invitation-service got from Okta (external users)."""
    changes = body.model_dump(exclude_unset=True)
    try:
        user = await service.update_okta(uid, changes, actor)
    except IntegrityError as exc:
        raise map_integrity_error(exc) from exc
    if user is None:
        raise ApiError(404, "not_found", "No external user with that uid")
    return user


@router.post("/{uid}/invite", response_model=UserOut)
@trusted_service_for(INVITATION_SERVICE)
@audited(
    entity="user",
    action="status_change",
    load=load_user,
    session=get_session,
    redact_fields=AUDIT_REDACT,
)
async def mark_invited(uid: uuid.UUID, service: Service, actor: Actor) -> object:
    """The invitation-service is about to send the first invitation: ``pending_approval`` ->
    ``invited``.

    The onboarding records its contact as ``pending_approval`` (no invitation yet). This is the only
    way the invitation-service changes a status. Calling it for a user that is already ``invited``
    is a 200 and writes nothing (a retry); an ``active`` or ``disabled`` user is a 409
    ``not_pending_approval``; an unknown or internal user is a 404.
    """
    user = await service.mark_invited(uid, actor)
    if user is None:
        raise ApiError(404, "not_found", "No external user with that uid")
    if user.status != UserStatus.INVITED:
        raise ApiError(409, "not_pending_approval", "The user is not waiting for an invitation")
    return user


@router.delete("/{uid}/invitation-bounce", status_code=204)
@trusted_service_for(INVITATION_SERVICE)
async def clear_invitation_bounce(uid: uuid.UUID, service: Service, actor: Actor) -> Response:
    """Forget the recorded bounce (the invitation-service sent a new invitation email)."""
    if await service.clear_invitation_bounce(uid, actor) is None:
        raise ApiError(404, "not_found", "No external user with that uid")
    return Response(status_code=204)


@router.delete("/{uid}", status_code=204)
@trusted_service_for(BFF_INTERNAL)
@audited(
    entity="user",
    action="status_change",
    load=load_user,
    session=get_session,
    redact_fields=AUDIT_REDACT,
)
async def disable_user(uid: uuid.UUID, service: Service, actor: Actor) -> Response:
    """Soft delete: the row stays (status 'disabled') and can be enabled again."""
    if await service.set_status(uid, UserStatus.DISABLED, actor) is None:
        raise not_found()
    return Response(status_code=204)


@router.post("/{uid}/enable", response_model=UserOut)
@trusted_service_for(BFF_INTERNAL)
@audited(
    entity="user",
    action="status_change",
    load=load_user,
    session=get_session,
    redact_fields=AUDIT_REDACT,
)
async def enable_user(uid: uuid.UUID, service: Service, actor: Actor) -> object:
    user = await service.set_status(uid, UserStatus.ACTIVE, actor)
    if user is None:
        raise not_found()
    return user


@router.post("/{uid}/tenants", response_model=UserOut)
@trusted_service_for(BFF_INTERNAL, INVITATION_SERVICE, WORKFLOW_RUNNER)
@audited(
    entity="user",
    action="update",
    load=load_user,
    session=get_session,
    redact_fields=AUDIT_REDACT,
)
async def add_tenant(
    uid: uuid.UUID,
    body: TenantLinkCreate,
    service: Service,
    actor: Actor,
    caller: Annotated[Caller, Depends(get_caller)],
) -> object:
    """Make the user a member of one more tenant (409 `already_member` if they already are).

    The tenant is named by uid or by tenant code. With `create_tenant` a code no tenant has yet
    creates a customer tenant. The invitation-service uses this when an address that already has an
    account is invited to another tenant (no invitation is sent).

    The workflow runner may add a customer contact (external user) to a customer (external) tenant
    only. Anything else it asks for (an unknown user, a staff user, an unknown tenant, an internal
    tenant) is one answer, 404 `not_found`: a leaked runner key learns nothing about which uids are
    staff or which tenants are internal.
    """
    if caller.service_name == WORKFLOW_RUNNER:
        target = await service.get(uid)
        if target is None or target.user_type != UserType.EXTERNAL:
            raise runner_not_found()
        tenant_uid = await runner_tenant_uid(
            service,
            body.tenant_uid,
            body.tenant_code,
            create=body.create_tenant,
            actor=actor,
            name=body.tenant_name,
        )
    elif body.tenant_uid is not None:
        tenant_uid = body.tenant_uid
    else:
        assert body.tenant_code is not None  # the schema guarantees one of the two
        tenant_uid = await service.tenant_uid_for_code(
            body.tenant_code, create=body.create_tenant, actor=actor, name=body.tenant_name
        )
    try:
        user = await service.add_tenant(uid, tenant_uid, actor)
    except IntegrityError as exc:
        raise map_integrity_error(exc) from exc
    if user is None:
        raise not_found()
    # ADR-0008: adding a member to a tenant is privileged, so every one is on record (ids only).
    log.info(
        "tenant_member_added",
        caller=caller.service_name,
        user_uid=str(uid),
        tenant_uid=str(tenant_uid),
    )
    return user


@router.delete("/{uid}/tenants/{tenant_uid}", status_code=204)
@trusted_service_for(BFF_INTERNAL)
@audited(
    entity="user",
    action="update",
    load=load_user,
    session=get_session,
    redact_fields=AUDIT_REDACT,
)
async def remove_tenant(
    uid: uuid.UUID, tenant_uid: uuid.UUID, service: Service, actor: Actor
) -> Response:
    """Remove a membership. A user always keeps at least one tenant (409 `last_tenant`)."""
    try:
        removed = await service.remove_tenant(uid, tenant_uid, actor)
    except LastTenantError:
        raise ApiError(409, "last_tenant", "A user must belong to at least one tenant") from None
    if not removed:
        raise ApiError(404, "not_found", "User or tenant membership not found")
    return Response(status_code=204)
