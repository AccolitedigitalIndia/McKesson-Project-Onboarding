"""Roles, permissions, the role -> permission mapping and staff role assignments.

Roles (``auth_group``) and permissions (``auth_permission``) belong to this portal alone: an admin
creates and changes them in the admin screen and assigns roles to staff (``user_group``). Nothing
here comes from Okta or McKesson systems. Who may call these routes is decided by the BFF in front
of this internal-only service.
"""

from __future__ import annotations

import uuid
from typing import Annotated

from authz_core import trusted_service_for
from fastapi import APIRouter, Depends, Query, Response
from mckesson_logging import get_logger
from sqlalchemy.exc import IntegrityError

from app.access_schemas import (
    AccessOut,
    GroupCreate,
    GroupOut,
    GroupPage,
    GroupPermissionCreate,
    GroupPermissionList,
    GroupPermissionOut,
    GroupPermissionSet,
    GroupUpdate,
    PermissionCreate,
    PermissionOut,
    PermissionPage,
    PermissionUpdate,
    UserGroupCreate,
    UserGroupOut,
    UserGroupPage,
)
from app.access_service import AccessService
from app.callers import BFF_INTERNAL
from app.deps import get_access_service, get_actor_uid
from app.errors import ApiError, RoleHasNoPermissionsError, map_integrity_error

log = get_logger(__name__)

Actor = Annotated[uuid.UUID | None, Depends(get_actor_uid)]
Service = Annotated[AccessService, Depends(get_access_service)]
Limit = Annotated[int, Query(ge=1, le=100)]
Offset = Annotated[int, Query(ge=0)]


def _not_found(what: str) -> ApiError:
    return ApiError(404, "not_found", f"{what} not found")


# --- permissions -------------------------------------------------------------------------------

permissions_router = APIRouter(prefix="/auth-permissions", tags=["permissions"])


@permissions_router.post("", status_code=201, response_model=PermissionOut)
@trusted_service_for(BFF_INTERNAL)
async def create_permission(
    body: PermissionCreate, service: Service, actor: Actor, response: Response
) -> object:
    try:
        row = await service.create_permission(body.code, body.description, body.is_active, actor)
    except IntegrityError as exc:
        raise map_integrity_error(exc) from exc
    response.headers["Location"] = f"/auth-permissions/{row.uid}"
    return row


@permissions_router.get("", response_model=PermissionPage)
@trusted_service_for(BFF_INTERNAL)
async def list_permissions(
    service: Service,
    q: Annotated[str | None, Query(max_length=100)] = None,
    is_active: bool | None = None,
    limit: Limit = 50,
    offset: Offset = 0,
) -> object:
    rows, total = await service.list_permissions(
        q=q, is_active=is_active, limit=limit, offset=offset
    )
    return {"items": rows, "total": total, "limit": limit, "offset": offset}


@permissions_router.get("/{uid}", response_model=PermissionOut)
@trusted_service_for(BFF_INTERNAL)
async def get_permission(uid: uuid.UUID, service: Service) -> object:
    row = await service.get_permission(uid)
    if row is None:
        raise _not_found("Permission")
    return row


@permissions_router.patch("/{uid}", response_model=PermissionOut)
@trusted_service_for(BFF_INTERNAL)
async def update_permission(
    uid: uuid.UUID, body: PermissionUpdate, service: Service, actor: Actor
) -> object:
    row = await service.update_permission(uid, body.model_dump(exclude_unset=True), actor)
    if row is None:
        raise _not_found("Permission")
    return row


@permissions_router.delete("/{uid}", status_code=204)
@trusted_service_for(BFF_INTERNAL)
async def delete_permission(uid: uuid.UUID, service: Service) -> Response:
    """409 ``in_use`` while a role carries it: deactivate it instead (PATCH ``is_active``)."""
    try:
        deleted = await service.delete_permission(uid)
    except IntegrityError:
        raise ApiError(
            409, "in_use", "A role still carries this permission; deactivate it instead"
        ) from None
    if not deleted:
        raise _not_found("Permission")
    return Response(status_code=204)


# --- groups (roles) ----------------------------------------------------------------------------

groups_router = APIRouter(prefix="/auth-groups", tags=["roles"])


@groups_router.post("", status_code=201, response_model=GroupOut)
@trusted_service_for(BFF_INTERNAL)
async def create_group(
    body: GroupCreate, service: Service, actor: Actor, response: Response
) -> object:
    try:
        row = await service.create_group(
            body.group_name, body.role_type, body.description, body.is_active, actor
        )
    except IntegrityError as exc:
        raise map_integrity_error(exc) from exc
    response.headers["Location"] = f"/auth-groups/{row.uid}"
    return row


@groups_router.get("", response_model=GroupPage)
@trusted_service_for(BFF_INTERNAL)
async def list_groups(
    service: Service,
    q: Annotated[str | None, Query(max_length=100)] = None,
    is_active: bool | None = None,
    limit: Limit = 50,
    offset: Offset = 0,
) -> object:
    rows, total = await service.list_groups(q=q, is_active=is_active, limit=limit, offset=offset)
    return {"items": rows, "total": total, "limit": limit, "offset": offset}


@groups_router.get("/{uid}", response_model=GroupOut)
@trusted_service_for(BFF_INTERNAL)
async def get_group(uid: uuid.UUID, service: Service) -> object:
    row = await service.get_group(uid)
    if row is None:
        raise _not_found("Role")
    return row


@groups_router.patch("/{uid}", response_model=GroupOut)
@trusted_service_for(BFF_INTERNAL)
async def update_group(uid: uuid.UUID, body: GroupUpdate, service: Service, actor: Actor) -> object:
    try:
        row = await service.update_group(uid, body.model_dump(exclude_unset=True), actor)
    except IntegrityError as exc:
        raise map_integrity_error(exc) from exc
    if row is None:
        raise _not_found("Role")
    return row


@groups_router.delete("/{uid}", status_code=204)
@trusted_service_for(BFF_INTERNAL)
async def delete_group(uid: uuid.UUID, service: Service) -> Response:
    """Also removes the role's permission mappings. 409 ``in_use`` while it is assigned to anyone:
    deactivate it instead (PATCH ``is_active``)."""
    try:
        deleted = await service.delete_group(uid)
    except IntegrityError:
        raise ApiError(
            409, "in_use", "This role is still assigned to staff; deactivate it instead"
        ) from None
    if not deleted:
        raise _not_found("Role")
    return Response(status_code=204)


# --- role <-> permission -----------------------------------------------------------------------


@groups_router.get("/{uid}/permissions", response_model=GroupPermissionList)
@trusted_service_for(BFF_INTERNAL)
async def list_group_permissions(uid: uuid.UUID, service: Service) -> object:
    rows = await service.list_group_permissions(uid)
    if rows is None:
        raise _not_found("Role")
    return {"items": rows}


@groups_router.put("/{uid}/permissions", response_model=GroupPermissionList)
@trusted_service_for(BFF_INTERNAL)
async def set_group_permissions(
    uid: uuid.UUID, body: GroupPermissionSet, service: Service, actor: Actor
) -> object:
    """Replace the role's permissions with exactly this list (what the admin screen saves)."""
    try:
        rows = await service.set_group_permissions(uid, body.permission_uids, actor)
    except IntegrityError as exc:
        raise map_integrity_error(exc) from exc
    if rows is None:
        raise _not_found("Role")
    return {"items": rows}


@groups_router.post("/{uid}/permissions", status_code=201, response_model=GroupPermissionOut)
@trusted_service_for(BFF_INTERNAL)
async def add_group_permission(
    uid: uuid.UUID, body: GroupPermissionCreate, service: Service, actor: Actor
) -> object:
    try:
        row = await service.add_group_permission(uid, body.permission_uid, actor)
    except IntegrityError as exc:
        raise map_integrity_error(exc) from exc
    if row is None:
        raise _not_found("Role")
    return row


@groups_router.delete("/{uid}/permissions/{permission_uid}", status_code=204)
@trusted_service_for(BFF_INTERNAL)
async def remove_group_permission(
    uid: uuid.UUID, permission_uid: uuid.UUID, service: Service
) -> Response:
    if not await service.remove_group_permission(uid, permission_uid):
        raise _not_found("Mapping")
    return Response(status_code=204)


# --- role assignments (user_group) -------------------------------------------------------------

user_groups_router = APIRouter(prefix="/user-groups", tags=["role assignments"])


@user_groups_router.post("", status_code=201, response_model=UserGroupOut)
@trusted_service_for(BFF_INTERNAL)
async def assign_role(
    body: UserGroupCreate, service: Service, actor: Actor, response: Response
) -> object:
    """Give a staff member a role. 409 ``already_assigned`` for a repeat; 422 for an external
    user, a user who is not in the tenant, an unknown role, a customer-contact role
    (``role_not_for_staff``), or a role that carries no active permission
    (``role_has_no_permissions``)."""
    try:
        row = await service.assign(body.user_uid, body.group_uid, body.tenant_uid, actor)
    except RoleHasNoPermissionsError as exc:
        log.warning(
            "role_assignment_refused",
            reason="role_has_no_permissions",
            user_uid=body.user_uid,
            group_uid=body.group_uid,
            tenant_uid=body.tenant_uid,
        )
        raise ApiError(
            422,
            "role_has_no_permissions",
            "The role carries no permission, so it cannot be given to staff",
        ) from exc
    except IntegrityError as exc:
        error = map_integrity_error(exc)
        log.warning(
            "role_assignment_refused",
            reason=error.code,
            user_uid=body.user_uid,
            group_uid=body.group_uid,
            tenant_uid=body.tenant_uid,
        )
        raise error from exc
    response.headers["Location"] = f"/user-groups/{row.uid}"
    return row


@user_groups_router.get("", response_model=UserGroupPage)
@trusted_service_for(BFF_INTERNAL)
async def list_assignments(
    service: Service,
    # Repeat it (``?user_uid=a&user_uid=b``) to list the assignments of several people at once.
    user_uid: Annotated[list[uuid.UUID] | None, Query(max_length=100)] = None,
    group_uid: uuid.UUID | None = None,
    tenant_uid: uuid.UUID | None = None,
    limit: Limit = 50,
    offset: Offset = 0,
) -> object:
    rows, total = await service.list_assignments(
        user_uids=user_uid, group_uid=group_uid, tenant_uid=tenant_uid, limit=limit, offset=offset
    )
    return {"items": rows, "total": total, "limit": limit, "offset": offset}


@user_groups_router.get("/{uid}", response_model=UserGroupOut)
@trusted_service_for(BFF_INTERNAL)
async def get_assignment(uid: uuid.UUID, service: Service) -> object:
    row = await service.get_assignment(uid)
    if row is None:
        raise _not_found("Role assignment")
    return row


@user_groups_router.delete("/{uid}", status_code=204)
@trusted_service_for(BFF_INTERNAL)
async def revoke_role(uid: uuid.UUID, service: Service, actor: Actor) -> Response:
    if not await service.revoke(uid, actor):
        raise _not_found("Role assignment")
    return Response(status_code=204)


# --- effective access --------------------------------------------------------------------------

access_router = APIRouter(prefix="/users", tags=["role assignments"])


@access_router.get("/{uid}/access", response_model=AccessOut)
@trusted_service_for(BFF_INTERNAL)
async def get_access(
    uid: uuid.UUID, service: Service, tenant_uid: uuid.UUID | None = None
) -> object:
    """What the staff member can do: active roles and the active permissions they carry, in the
    tenant asked for, or added together over every internal tenant they belong to."""
    result = await service.access(uid, tenant_uid)
    if result is None:
        raise _not_found("User")
    groups, permissions = result
    return {"user_uid": uid, "tenant_uid": tenant_uid, "groups": groups, "permissions": permissions}


routers = [permissions_router, groups_router, user_groups_router, access_router]
