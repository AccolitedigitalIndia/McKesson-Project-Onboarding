from __future__ import annotations

import uuid
from typing import Annotated

from authz_core import trusted_service_for
from fastapi import APIRouter, Depends, Response

from app.callers import WORKFLOW_RUNNER
from app.deps import get_actor_uid, get_user_service
from app.schemas import TenantCreate, TenantOut
from app.service import UserService

router = APIRouter(prefix="/tenants", tags=["tenants"])

Service = Annotated[UserService, Depends(get_user_service)]
Actor = Annotated[uuid.UUID | None, Depends(get_actor_uid)]


@router.post("", response_model=TenantOut, status_code=201)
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
