from __future__ import annotations

import uuid
from typing import Annotated

from authz_core import Caller, get_caller, trusted_service_for
from fastapi import APIRouter, Depends, Query, Response
from mckesson_db.constants import UserStatus, UserType
from sqlalchemy.exc import IntegrityError

from app.callers import BFF_CUSTOMER, BFF_INTERNAL, INVITATION_SERVICE
from app.deps import get_actor_uid, get_user_service
from app.errors import (
    ApiError,
    InactiveDaysRequiredError,
    LastTenantError,
    map_integrity_error,
)
from app.schemas import (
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

router = APIRouter(prefix="/users", tags=["users"])

Service = Annotated[UserService, Depends(get_user_service)]
Actor = Annotated[uuid.UUID | None, Depends(get_actor_uid)]


def not_found() -> ApiError:
    return ApiError(404, "not_found", "User not found")


@router.post("", status_code=201, response_model=UserOut)
@trusted_service_for(INVITATION_SERVICE)
async def create_user(
    body: UserCreate, service: Service, actor: Actor, response: Response
) -> object:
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


@router.get("/{uid}", response_model=UserOut)
@trusted_service_for(BFF_INTERNAL)
async def get_user(uid: uuid.UUID, service: Service) -> object:
    user = await service.get(uid)
    if user is None:
        raise not_found()
    return user


@router.get("", response_model=UserList)
@trusted_service_for(INVITATION_SERVICE, BFF_INTERNAL)  # the staff app lists staff to give roles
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
async def disable_user(uid: uuid.UUID, service: Service, actor: Actor) -> Response:
    """Soft delete: the row stays (status 'disabled') and can be enabled again."""
    if await service.set_status(uid, UserStatus.DISABLED, actor) is None:
        raise not_found()
    return Response(status_code=204)


@router.post("/{uid}/enable", response_model=UserOut)
@trusted_service_for(BFF_INTERNAL)
async def enable_user(uid: uuid.UUID, service: Service, actor: Actor) -> object:
    user = await service.set_status(uid, UserStatus.ACTIVE, actor)
    if user is None:
        raise not_found()
    return user


@router.post("/{uid}/tenants", response_model=UserOut)
@trusted_service_for(BFF_INTERNAL, INVITATION_SERVICE)
async def add_tenant(
    uid: uuid.UUID, body: TenantLinkCreate, service: Service, actor: Actor
) -> object:
    """Make the user a member of one more tenant (409 `already_member` if they already are).

    The tenant is named by uid or by tenant code. With `create_tenant` a code no tenant has yet
    creates a customer tenant. The invitation-service uses this when an address that already has an
    account is invited to another tenant (no invitation is sent).
    """
    tenant_uid = body.tenant_uid
    if tenant_uid is None:
        assert body.tenant_code is not None  # the schema guarantees one of the two
        tenant_uid = await service.tenant_uid_for_code(
            body.tenant_code, create=body.create_tenant, actor=actor
        )
    try:
        user = await service.add_tenant(uid, tenant_uid, actor)
    except IntegrityError as exc:
        raise map_integrity_error(exc) from exc
    if user is None:
        raise not_found()
    return user


@router.delete("/{uid}/tenants/{tenant_uid}", status_code=204)
@trusted_service_for(BFF_INTERNAL)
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
