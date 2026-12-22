"""Customer tenants: the workflow runner makes the tenant of a case before its contact.

The case-flow routes at the end (the primary contact, who may work the case) are the runner's too.
"""

from __future__ import annotations

import uuid
from typing import Annotated

from authz_core import trusted_service_for
from fastapi import APIRouter, Depends, Query, Response
from mckesson_logging import get_logger

from app.callers import WORKFLOW_RUNNER
from app.deps import get_actor_uid, get_user_service
from app.errors import ApiError
from app.refusals import log_refused
from app.schemas import (
    CustomerTenantCreate,
    CustomerTenantOut,
    PrimaryContact,
    PrimaryContactOut,
    PrimaryUsersOut,
    StaffInTenantOut,
    TenantCreate,
    TenantList,
    TenantOut,
)
from app.service import UserService

MAX_BATCH = 200

log = get_logger(__name__)

router = APIRouter(prefix="/tenants", tags=["tenants"])
# The case-flow routes (a tenant per Salesforce Account, the primary contact, the staff check) keep
# their own paths; they sit on a second router because `router` carries the /tenants prefix.
case_router = APIRouter(tags=["tenants"])

Service = Annotated[UserService, Depends(get_user_service)]
Actor = Annotated[uuid.UUID | None, Depends(get_actor_uid)]


@router.post("", response_model=TenantOut, responses={201: {"model": TenantOut}})
@trusted_service_for(WORKFLOW_RUNNER)
async def create_tenant(
    body: TenantCreate, service: Service, actor: Actor, response: Response
) -> object:
    """Make the customer (external) tenant with this code and name.

    Repeat-safe: 201 when this call made it; 200 with the tenant that exists when an external
    tenant already has the code (its name is not changed). 409 ``tenant_code_taken`` when the code
    belongs to an internal tenant; 422 for a code or name the schema refuses.
    """
    tenant, created = await service.ensure_tenant(body.tenant_code, body.name, actor)
    response.status_code = 201 if created else 200
    return TenantOut(
        uid=tenant.uid,
        tenant_code=tenant.tenant_code,
        tenant_type=tenant.tenant_type,
        name=tenant.name,
        status=tenant.status,
        created=created,
    )


def _out(tenant: object) -> TenantOut:
    return TenantOut.model_validate(tenant)


@router.get("", response_model=TenantList)
@trusted_service_for(WORKFLOW_RUNNER)
async def list_tenants(
    service: Service,
    uids: Annotated[str, Query(min_length=1, max_length=MAX_BATCH * 37)],
) -> object:
    """The tenants with these uids (``uids`` is a comma list, at most 200). A uid no tenant has is
    left out. The runner reads the names of a page of cases with one call.

    Internal tenants are answered too, on purpose: a case names the internal tenant that works it
    (``owning_tenant_uid``, e.g. Provider Solutions) and the runner shows that name. Only the
    uid, code, name, type and status come back, and only to the runner's key."""
    try:
        parts = [part.strip() for part in uids.split(",")]
        wanted = list(dict.fromkeys(uuid.UUID(part) for part in parts if part))
    except ValueError:
        log_refused("list_tenants", "invalid_uids")
        raise ApiError(422, "invalid_uids", "uids must be a comma list of tenant ids") from None
    if len(wanted) > MAX_BATCH:
        log_refused("list_tenants", "too_many_uids")
        raise ApiError(422, "too_many_uids", f"at most {MAX_BATCH} tenant ids in one call")
    return {"items": [_out(t) for t in await service.list_tenants(wanted)]}


@router.get("/by-name", response_model=TenantList)
@trusted_service_for(WORKFLOW_RUNNER)
async def tenants_by_name(
    service: Service,
    name: Annotated[str, Query(min_length=1, max_length=200)],
) -> object:
    """The customer (external) tenants whose name equals ``name``, ignoring case and the spaces at
    both ends. The answer is truncated at 5: a caller must not read the count as exact, only
    whether there is any. The runner asks before it makes a customer: a customer name is unique.
    Internal tenants are never answered. Declared before ``/{uid}`` so the path is not read as a
    uid."""
    return {"items": [_out(t) for t in await service.customer_tenants_named(name)]}


@router.get("/{uid}", response_model=TenantOut)
@trusted_service_for(WORKFLOW_RUNNER)
async def get_tenant(uid: uuid.UUID, service: Service) -> object:
    """One tenant (see ``list_tenants``: an internal tenant is answered too, for the owning tenant
    of a case)."""
    tenant = await service.get_tenant(uid)
    if tenant is None:
        raise ApiError(404, "not_found", "Tenant not found")
    return _out(tenant)


@case_router.post("/tenant", response_model=CustomerTenantOut, status_code=201)
@trusted_service_for(WORKFLOW_RUNNER)
async def create_customer_tenant(
    body: CustomerTenantCreate, service: Service, actor: Actor, response: Response
) -> CustomerTenantOut:
    """The customer tenant of this Salesforce Account: 201 when this call made it, 200 when it
    already existed (a returning customer, or the same event sent again). Safe to repeat."""
    tenant_uid, created = await service.create_customer_tenant(
        body.tenant_code, body.name, body.salesforce_account_id, actor
    )
    if not created:
        response.status_code = 200
    return CustomerTenantOut(tenant_uid=tenant_uid, created=created)


@case_router.put("/tenants/{tenant_uid}/primary-contact", response_model=PrimaryContactOut)
@trusted_service_for(WORKFLOW_RUNNER)
async def put_primary_contact(
    tenant_uid: uuid.UUID, body: PrimaryContact, service: Service, actor: Actor
) -> PrimaryContactOut:
    """Record the person who leads the onboarding as a user of the tenant, `pending_approval`
    (recorded, not invited: the invitation is a workflow step).

    * a new person becomes the tenant's primary user, or a plain member when it has one already;
    * a person who already is a user is added to the tenant (never made twice);
    * with `current_user_uid`, a changed email corrects that user while nothing has happened to
      them (409 `primary_user_already_invited` after that, 409 `email_in_use` for a taken email);
    * the primary user of another customer cannot be a second primary here (409
      `primary_user_conflict`).
    Safe to repeat: the same contact again is `unchanged`."""
    name = " ".join(x for x in (body.first_name, body.last_name) if x)
    user_uid, outcome, is_primary = await service.put_primary_contact(
        tenant_uid,
        email=body.email,
        display_name=name or body.email.split("@", 1)[0],
        current_user_uid=body.current_user_uid,
        actor=actor,
    )
    return PrimaryContactOut(user_uid=user_uid, outcome=outcome, is_primary=is_primary)


@case_router.get("/tenants/{tenant_uid}/primary-users", response_model=PrimaryUsersOut)
@trusted_service_for(WORKFLOW_RUNNER)
async def primary_users(tenant_uid: uuid.UUID, service: Service) -> PrimaryUsersOut:
    """The tenant's primary users and its number of external members (the runner's check that an
    onboarding has exactly one primary)."""
    user_uids, member_count = await service.primary_users_of_tenant(tenant_uid)
    return PrimaryUsersOut(user_uids=user_uids, member_count=member_count)


@case_router.get("/tenants/{tenant_uid}/staff/{user_uid}", response_model=StaffInTenantOut)
@trusted_service_for(WORKFLOW_RUNNER)
async def staff_in_tenant(
    tenant_uid: uuid.UUID, user_uid: uuid.UUID, service: Service
) -> StaffInTenantOut:
    """Is this user an active staff member of the tenant, and which roles do they hold? The runner
    asks before it gives a case to a specialist and decides from the answer.
    404 `user_not_found`."""
    found = await service.staff_in_tenant(user_uid, tenant_uid)
    if found is None:
        raise ApiError(404, "user_not_found", "No user has that uid")
    return StaffInTenantOut(
        user_uid=user_uid,
        tenant_uid=tenant_uid,
        active_internal=found.active_internal,
        member=found.member,
        roles=found.roles,
    )
