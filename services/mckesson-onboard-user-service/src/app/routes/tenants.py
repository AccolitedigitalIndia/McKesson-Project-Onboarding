"""Customer tenants: the workflow runner makes the tenant of a case before its contact."""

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
from app.schemas import TenantCreate, TenantList, TenantOut
from app.service import UserService

MAX_BATCH = 200

log = get_logger(__name__)

router = APIRouter(prefix="/tenants", tags=["tenants"])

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
