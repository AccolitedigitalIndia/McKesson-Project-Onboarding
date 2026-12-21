from __future__ import annotations

import uuid
from typing import Annotated

from authz_core import trusted_service_for
from fastapi import APIRouter, Depends, Response

from app.callers import WORKFLOW_RUNNER
from app.deps import get_actor_uid, get_user_service
from app.errors import ApiError
from app.schemas import (
    PrimaryContact,
    PrimaryContactOut,
    PrimaryUsersOut,
    StaffInTenantOut,
    TenantCreate,
    TenantOut,
)
from app.service import UserService

router = APIRouter(tags=["tenants"])

Service = Annotated[UserService, Depends(get_user_service)]
Actor = Annotated[uuid.UUID | None, Depends(get_actor_uid)]


@router.post("/tenant", response_model=TenantOut, status_code=201)
@trusted_service_for(WORKFLOW_RUNNER)
async def create_tenant(
    body: TenantCreate, service: Service, actor: Actor, response: Response
) -> TenantOut:
    """The customer tenant of this Salesforce Account: 201 when this call made it, 200 when it
    already existed (a returning customer, or the same event sent again). Safe to repeat."""
    tenant_uid, created = await service.create_customer_tenant(
        body.tenant_code, body.name, body.salesforce_account_id, actor
    )
    if not created:
        response.status_code = 200
    return TenantOut(tenant_uid=tenant_uid, created=created)


@router.put("/tenants/{tenant_uid}/primary-contact", response_model=PrimaryContactOut)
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


@router.get("/tenants/{tenant_uid}/primary-users", response_model=PrimaryUsersOut)
@trusted_service_for(WORKFLOW_RUNNER)
async def primary_users(tenant_uid: uuid.UUID, service: Service) -> PrimaryUsersOut:
    """The tenant's primary users and its number of external members (the runner's check that an
    onboarding has exactly one primary)."""
    user_uids, member_count = await service.primary_users_of_tenant(tenant_uid)
    return PrimaryUsersOut(user_uids=user_uids, member_count=member_count)


@router.get("/tenants/{tenant_uid}/staff/{user_uid}", response_model=StaffInTenantOut)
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
