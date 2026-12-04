from __future__ import annotations

import uuid
from typing import Annotated

from authz_core import trusted_service_for
from fastapi import APIRouter, Depends, Query, Response
from mckesson_db.constants import UserStatus, UserType
from sqlalchemy.exc import IntegrityError

from app.callers import BFF_CUSTOMER, BFF_INTERNAL, INVITATION_SERVICE
from app.deps import get_actor_uid, get_repository
from app.errors import ApiError, map_integrity_error
from app.repository import LastTenantError, UserRepository
from app.schemas import (
    InvitationBounceCreate,
    OktaDetailsUpdate,
    TenantLinkCreate,
    UserCreate,
    UserOut,
    UserPage,
    UserUpdate,
)

router = APIRouter(prefix="/users", tags=["users"])

Repo = Annotated[UserRepository, Depends(get_repository)]
Actor = Annotated[uuid.UUID | None, Depends(get_actor_uid)]


def not_found() -> ApiError:
    return ApiError(404, "not_found", "User not found")


@router.post("", status_code=201, response_model=UserOut)
@trusted_service_for(INVITATION_SERVICE)
async def create_user(body: UserCreate, repo: Repo, actor: Actor, response: Response) -> object:
    try:
        user = await repo.create(body, actor)
    except IntegrityError as exc:
        raise map_integrity_error(exc) from exc
    response.headers["Location"] = f"/users/{user.uid}"
    return user


@router.post("/invitation-bounces", response_model=UserOut)
@trusted_service_for(BFF_CUSTOMER)
async def record_invitation_bounce(
    body: InvitationBounceCreate, repo: Repo, actor: Actor
) -> object:
    """Mark the invitation of the external user still `invited` at this email as bounced.

    404 `no_invitation` when no such user exists: the caller logs it and moves on.
    """
    user = await repo.mark_invitation_bounced(
        str(body.email), body.okta_event_id, body.occurred_at, actor
    )
    if user is None:
        raise ApiError(404, "no_invitation", "No pending invitation for that email")
    return user


@router.get("/{uid}", response_model=UserOut)
@trusted_service_for(BFF_INTERNAL)
async def get_user(uid: uuid.UUID, repo: Repo) -> object:
    user = await repo.get(uid)
    if user is None:
        raise not_found()
    return user


@router.get("", response_model=UserPage)
@trusted_service_for(INVITATION_SERVICE)
async def list_users(
    repo: Repo,
    tenant_uid: uuid.UUID | None = None,
    user_type: UserType | None = None,
    status: UserStatus | None = None,
    email: Annotated[str | None, Query(max_length=320)] = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> object:
    users, total = await repo.list_users(
        tenant_uid=tenant_uid,
        user_type=user_type,
        status=status,
        email=email,
        limit=limit,
        offset=offset,
    )
    return {"items": users, "total": total, "limit": limit, "offset": offset}


@router.patch("/{uid}", response_model=UserOut)
@trusted_service_for(BFF_INTERNAL)
async def update_user(uid: uuid.UUID, body: UserUpdate, repo: Repo, actor: Actor) -> object:
    changes = body.model_dump(exclude_unset=True)
    try:
        user = await repo.update(uid, changes, actor)
    except IntegrityError as exc:
        raise map_integrity_error(exc) from exc
    if user is None:
        raise not_found()
    return user


@router.patch("/{uid}/okta", response_model=UserOut)
@trusted_service_for(INVITATION_SERVICE)
async def update_okta_details(
    uid: uuid.UUID, body: OktaDetailsUpdate, repo: Repo, actor: Actor
) -> object:
    """Record the Okta user id / status the invitation-service got from Okta (external users)."""
    changes = body.model_dump(exclude_unset=True)
    try:
        user = await repo.update_okta(uid, changes, actor)
    except IntegrityError as exc:
        raise map_integrity_error(exc) from exc
    if user is None:
        raise ApiError(404, "not_found", "No external user with that uid")
    return user


@router.delete("/{uid}/invitation-bounce", status_code=204)
@trusted_service_for(INVITATION_SERVICE)
async def clear_invitation_bounce(uid: uuid.UUID, repo: Repo, actor: Actor) -> Response:
    """Forget the recorded bounce (the invitation-service sent a new invitation email)."""
    if await repo.clear_invitation_bounce(uid, actor) is None:
        raise ApiError(404, "not_found", "No external user with that uid")
    return Response(status_code=204)


@router.delete("/{uid}", status_code=204)
@trusted_service_for(BFF_INTERNAL)
async def disable_user(uid: uuid.UUID, repo: Repo, actor: Actor) -> Response:
    """Soft delete: the row stays (status 'disabled') and can be enabled again."""
    if await repo.set_status(uid, UserStatus.DISABLED, actor) is None:
        raise not_found()
    return Response(status_code=204)


@router.post("/{uid}/enable", response_model=UserOut)
@trusted_service_for(BFF_INTERNAL)
async def enable_user(uid: uuid.UUID, repo: Repo, actor: Actor) -> object:
    user = await repo.set_status(uid, UserStatus.ACTIVE, actor)
    if user is None:
        raise not_found()
    return user


@router.post("/{uid}/tenants", response_model=UserOut)
@trusted_service_for(BFF_INTERNAL)
async def add_tenant(uid: uuid.UUID, body: TenantLinkCreate, repo: Repo, actor: Actor) -> object:
    """Make the user a member of one more tenant (409 `already_member` if they already are)."""
    try:
        user = await repo.add_tenant(uid, body.tenant_uid, actor)
    except IntegrityError as exc:
        raise map_integrity_error(exc) from exc
    if user is None:
        raise not_found()
    return user


@router.delete("/{uid}/tenants/{tenant_uid}", status_code=204)
@trusted_service_for(BFF_INTERNAL)
async def remove_tenant(uid: uuid.UUID, tenant_uid: uuid.UUID, repo: Repo) -> Response:
    """Remove a membership. A user always keeps at least one tenant (409 `last_tenant`)."""
    try:
        removed = await repo.remove_tenant(uid, tenant_uid)
    except LastTenantError:
        raise ApiError(409, "last_tenant", "A user must belong to at least one tenant") from None
    if not removed:
        raise ApiError(404, "not_found", "User or tenant membership not found")
    return Response(status_code=204)
