"""Roles, permissions, the role -> permission mapping and staff role assignments.

Roles (``auth_group``) and permissions (``auth_permission``) belong to this portal alone: an admin
creates and changes them in the admin screen and assigns roles to staff (``user_group``). Nothing
here comes from Okta or McKesson systems. Who may call these routes is decided by the BFF in front
of this internal-only service.
"""

from __future__ import annotations

import uuid
from typing import Annotated

from audit_core import AuditContext, audited
from authz_core import trusted_service_for
from fastapi import APIRouter, Depends, Query, Response
from mckesson_db.constants import RoleType
from mckesson_logging import get_logger
from sqlalchemy.exc import IntegrityError, SQLAlchemyError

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
    ReasonBody,
    RoleMemberList,
    StaffCheckOut,
    UserGroupCreate,
    UserGroupOut,
    UserGroupPage,
)
from app.access_service import AccessService
from app.callers import BFF_INTERNAL, CONFIGURATOR_SERVICE, WORKFLOW_RUNNER
from app.db import get_session
from app.deps import get_access_service, get_actor_uid
from app.errors import ApiError, RoleHasNoPermissionsError, map_integrity_error
from app.refusals import log_refused

log = get_logger(__name__)

Actor = Annotated[uuid.UUID | None, Depends(get_actor_uid)]
Service = Annotated[AccessService, Depends(get_access_service)]


# MPL-1184: who gained or lost a role or a permission is on record (ids only, no personal data).
# Bookkeeping columns: a call that changes only these is not a change worth recording.
AUDIT_IGNORE = ("updated_at", "updated_by")


async def load_assignment(service: AccessService, uid: uuid.UUID) -> object | None:
    """A role assignment as it is now (its row, active or not)."""
    return await service.get_assignment(uid)


def load_created(result: object) -> object:
    """The row a create route has just made (the route's return value)."""
    return result


async def load_role_permissions(service: AccessService, uid: uuid.UUID) -> dict[str, object] | None:
    """The permissions a role holds now, as a sorted list of permission ids."""
    rows = await service.list_group_permissions(uid)
    if rows is None:
        return None
    held = sorted(str(r.permission_uid) for r in rows)  # the query keeps the active mappings only
    return {"uid": str(uid), "permission_uids": held}


def reason_of(ctx: AuditContext) -> str:
    """The reason the administrator gave: every route that changes a permission or a role takes it
    in its body (required, so the schema has already refused a call without one)."""
    return str(ctx.kwargs["body"].reason)


def _target(uid: uuid.UUID | None, result: object) -> uuid.UUID:
    """The id the route was given, or (a create) the id of the row it made."""
    if uid is not None:
        return uid
    made: uuid.UUID = result.uid  # type: ignore[attr-defined]
    return made


async def load_permission(
    service: AccessService, uid: uuid.UUID | None = None, result: object = None
) -> dict[str, object] | None:
    """A permission as it is now: its id, code, description and whether it is on. A create has no
    ``uid`` argument, so the row the route made says which one to read (a fresh read, not the
    object the route returned)."""
    row = await service.get_permission(_target(uid, result))
    if row is None:
        return None
    return {
        "uid": str(row.uid),
        "code": row.code,
        "description": row.description,
        "is_active": row.is_active,
    }


async def load_group(
    service: AccessService, uid: uuid.UUID | None = None, result: object = None
) -> dict[str, object] | None:
    """A role as it is now: its id, name, type, description and whether it is on."""
    row = await service.get_group(_target(uid, result))
    if row is None:
        return None
    return {
        "uid": str(row.uid),
        "group_name": row.group_name,
        "role_type": row.role_type,
        "description": row.description,
        "is_active": row.is_active,
    }


Limit = Annotated[int, Query(ge=1, le=100)]
Offset = Annotated[int, Query(ge=0)]


def _not_found(what: str) -> ApiError:
    return ApiError(404, "not_found", f"{what} not found")


# --- permissions -------------------------------------------------------------------------------

permissions_router = APIRouter(prefix="/auth-permissions", tags=["permissions"])


@permissions_router.post("", status_code=201, response_model=PermissionOut)
@trusted_service_for(BFF_INTERNAL)
@audited(
    entity="permission",
    action="create",
    load=load_permission,
    session=get_session,
    reason=reason_of,
)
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
@audited(
    entity="permission",
    action="update",
    load=load_permission,
    session=get_session,
    reason=reason_of,
    ignore_fields=AUDIT_IGNORE,
)
async def update_permission(
    uid: uuid.UUID, body: PermissionUpdate, service: Service, actor: Actor
) -> object:
    changes = body.model_dump(exclude_unset=True, exclude={"reason"})
    row = await service.update_permission(uid, changes, actor)
    if row is None:
        raise _not_found("Permission")
    return row


@permissions_router.delete("/{uid}", status_code=204)
@trusted_service_for(BFF_INTERNAL)
@audited(
    entity="permission",
    action="status_change",
    load=load_permission,
    session=get_session,
    reason=reason_of,
)
async def delete_permission(
    uid: uuid.UUID, body: ReasonBody, service: Service, actor: Actor
) -> Response:
    """Deactivates the permission; the row is kept (same as PATCH ``is_active=false``). 404 if it
    does not exist or is already inactive. The body carries the reason."""
    if not await service.deactivate_permission(uid, actor):
        raise _not_found("Permission")
    return Response(status_code=204)


# --- groups (roles) ----------------------------------------------------------------------------

groups_router = APIRouter(prefix="/auth-groups", tags=["roles"])


@groups_router.post("", status_code=201, response_model=GroupOut)
@trusted_service_for(BFF_INTERNAL)
@audited(
    entity="role",
    action="create",
    load=load_group,
    session=get_session,
    reason=reason_of,
)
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
@audited(
    entity="role",
    action="update",
    load=load_group,
    session=get_session,
    reason=reason_of,
    ignore_fields=AUDIT_IGNORE,
)
async def update_group(uid: uuid.UUID, body: GroupUpdate, service: Service, actor: Actor) -> object:
    changes = body.model_dump(exclude_unset=True, exclude={"reason"})
    try:
        row = await service.update_group(uid, changes, actor)
    except IntegrityError as exc:
        raise map_integrity_error(exc) from exc
    if row is None:
        raise _not_found("Role")
    return row


@groups_router.delete("/{uid}", status_code=204)
@trusted_service_for(BFF_INTERNAL)
@audited(
    entity="role",
    action="status_change",
    load=load_group,
    session=get_session,
    reason=reason_of,
)
async def delete_group(
    uid: uuid.UUID, body: ReasonBody, service: Service, actor: Actor
) -> Response:
    """Deactivates the role; the row, its permission mappings and its assignments are kept (same as
    PATCH ``is_active=false``). 404 if it does not exist or is already inactive. The body carries
    the reason."""
    if not await service.deactivate_group(uid, actor):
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
@audited(
    entity="role_permissions",
    action="update",
    load=load_role_permissions,
    session=get_session,
    reason=reason_of,
    ignore_fields=AUDIT_IGNORE,
)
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
@audited(
    entity="role_permissions",
    action="update",
    load=load_role_permissions,
    session=get_session,
    reason=reason_of,
    ignore_fields=AUDIT_IGNORE,
)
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
@audited(
    entity="role_permissions",
    action="update",
    load=load_role_permissions,
    session=get_session,
    reason=reason_of,
    ignore_fields=AUDIT_IGNORE,
)
async def remove_group_permission(
    uid: uuid.UUID, permission_uid: uuid.UUID, body: ReasonBody, service: Service, actor: Actor
) -> Response:
    """Deactivates the mapping; the row is kept. 404 if there is no active one. The body carries
    the reason."""
    if not await service.remove_group_permission(uid, permission_uid, actor):
        raise _not_found("Mapping")
    return Response(status_code=204)


# --- role assignments (user_group) -------------------------------------------------------------

user_groups_router = APIRouter(prefix="/user-groups", tags=["role assignments"])


@user_groups_router.post("", status_code=201, response_model=UserGroupOut)
@trusted_service_for(BFF_INTERNAL)
@audited(
    entity="user_group",
    action="create",
    load=load_created,
    session=get_session,
    tenant_uid="tenant_uid",
    ignore_fields=AUDIT_IGNORE,
)
async def assign_role(
    body: UserGroupCreate, service: Service, actor: Actor, response: Response
) -> object:
    """Give a role: a staff member an internal role, a customer contact an external role (the
    external teams). 409 ``already_assigned`` for a repeat; 422 for a user who is not in the
    tenant, an unknown user or role, a contact with an internal role (``not_staff``), staff with
    a customer-contact role (``role_not_for_staff``), or a role that carries no active permission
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
    except ApiError as error:
        log.warning(
            "role_assignment_refused",
            reason=error.code,
            user_uid=body.user_uid,
            group_uid=body.group_uid,
            tenant_uid=body.tenant_uid,
        )
        raise
    except IntegrityError as exc:
        mapped = map_integrity_error(exc)
        log.warning(
            "role_assignment_refused",
            reason=mapped.code,
            user_uid=body.user_uid,
            group_uid=body.group_uid,
            tenant_uid=body.tenant_uid,
        )
        raise mapped from exc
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
@audited(
    entity="user_group",
    action="status_change",
    load=load_assignment,
    session=get_session,
    tenant_uid="tenant_uid",
    ignore_fields=AUDIT_IGNORE,
)
async def revoke_role(uid: uuid.UUID, service: Service, actor: Actor) -> Response:
    """Deactivates the assignment; the row is kept. 404 if there is no active one."""
    if not await service.revoke(uid, actor):
        raise _not_found("Role assignment")
    return Response(status_code=204)


# --- effective access --------------------------------------------------------------------------

access_router = APIRouter(prefix="/users", tags=["role assignments"])


@access_router.get("/{uid}/access", response_model=AccessOut)
# the runner and the configurator service read a person's permissions on every call
@trusted_service_for(BFF_INTERNAL, WORKFLOW_RUNNER, CONFIGURATOR_SERVICE)
async def get_access(
    uid: uuid.UUID, service: Service, tenant_uid: uuid.UUID | None = None
) -> object:
    """What the staff member can do: active roles and the active permissions they carry, in the
    tenant asked for, or added together over every internal tenant they belong to.

    Callers other than the staff app (the runner, the configurator service) may ask about any uid
    and tenant: this is an unrestricted read for those two trusted callers (they hold a key of their
    own), and they get back that one person's roles and permissions, nothing else. A user who is
    not an active staff member (disabled, pending, a customer contact) gets empty lists, which the
    callers treat as a refusal. A store error (any database or driver error) is a 503, never a 200
    with fewer or more permissions: a caller must treat anything but 200 as a refusal.
    """
    try:
        result = await service.access(uid, tenant_uid)
    except (SQLAlchemyError, OSError) as exc:
        log.error("access_store_unavailable", user_uid=uid, error_type=type(exc).__name__)
        raise ApiError(503, "store_unavailable", "Permissions cannot be read now") from exc
    if result is None:
        raise _not_found("User")
    groups, permissions = result
    return {"user_uid": uid, "tenant_uid": tenant_uid, "groups": groups, "permissions": permissions}


@access_router.get("/{uid}/staff-check", response_model=StaffCheckOut)
@trusted_service_for(WORKFLOW_RUNNER)
async def staff_check(uid: uuid.UUID, tenant_uid: uuid.UUID, service: Service) -> object:
    """Whether the user is active internal staff with at least one role and a member of the tenant
    (the runner asks before it makes someone the owner of a case)."""
    eligible = await service.is_staff_of_tenant(uid, tenant_uid)
    return {"user_uid": uid, "tenant_uid": tenant_uid, "eligible": eligible}


# --- who holds a role --------------------------------------------------------------------------

members_router = APIRouter(prefix="/role-members", tags=["role assignments"])
MAX_TENANTS = 200


@members_router.get("", response_model=RoleMemberList)
@trusted_service_for(WORKFLOW_RUNNER)
async def role_members(
    service: Service,
    role: Annotated[str, Query(min_length=1, max_length=100)],
    tenant_uids: Annotated[str | None, Query(max_length=MAX_TENANTS * 37)] = None,
) -> object:
    """The active users who hold a role (``group_name``), by display name: the staff to pick from
    for a task, and who may do a team's work. A user of the role's own type only (an internal role:
    staff; an external role: a customer contact). With ``tenant_uids`` (a comma list) only those who
    hold the role in one of these tenants.

    Without ``tenant_uids`` every holder is listed, which is allowed for an INTERNAL role only (the
    staff to pick from: staff are not tenant data). An EXTERNAL role (a customer contact) must come
    with ``tenant_uids``: 422 ``tenant_uids_required``, so the runner can never list the contacts of
    every customer at once."""
    wanted: list[uuid.UUID] | None = None
    if tenant_uids is not None:
        try:
            wanted = [uuid.UUID(part.strip()) for part in tenant_uids.split(",") if part.strip()]
        except ValueError:
            log_refused("role_members", "invalid_uids")
            raise ApiError(422, "invalid_uids", "tenant_uids must be a comma list of ids") from None
        if len(wanted) > MAX_TENANTS:
            log_refused("role_members", "too_many_uids")
            raise ApiError(422, "too_many_uids", f"at most {MAX_TENANTS} tenant ids")
    elif RoleType.EXTERNAL in await service.role_types(role):
        log_refused("role_members", "tenant_uids_required")
        raise ApiError(
            422,
            "tenant_uids_required",
            "A customer role is listed per tenant: pass tenant_uids",
        )
    rows = await service.role_members(role, wanted)
    return {"role": role, "items": [{"user_uid": u, "display_name": n} for u, n in rows]}


routers = [permissions_router, groups_router, user_groups_router, access_router, members_router]
