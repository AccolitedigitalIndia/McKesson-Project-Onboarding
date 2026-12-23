"""``GET /staff?role=``: the active internal users who hold a role, to pick from.

For a task that asks the person to name a user (the owner of a case). It gives the id and the
display name, never an email. 422: no role named, or a role that is not listable (``listable``).
``tenant_uid`` narrows the list to one tenant; a caller who may see every tenant must pass it for a
role of customer contacts (422 ``tenant_required_for_external_role``, the user-service's rule).
"""

from __future__ import annotations

import uuid
from typing import Annotated

from authz_core import trusted_service_for
from fastapi import APIRouter, Depends, Query
from mckesson_db.access import TenantScope
from mckesson_logging import get_logger
from pydantic import BaseModel

from app.callers import BFF_INTERNAL
from app.deps import needs_any, required_scope
from app.errors import ApiError
from app.permissions import VIEW
from app.repository.staff import StaffRepository
from app.roles import listable

log = get_logger(__name__)
router = APIRouter(tags=["staff"])


class StaffOut(BaseModel):
    user_id: uuid.UUID
    display_name: str
    role: str


@router.get("/staff", response_model=list[StaffOut], dependencies=[Depends(needs_any(*VIEW))])
@trusted_service_for(BFF_INTERNAL)
async def list_staff(
    role: Annotated[str, Query(min_length=1, max_length=100)],
    scope: Annotated[TenantScope, Depends(required_scope)],
    tenant_uid: Annotated[uuid.UUID | None, Query()] = None,
) -> list[StaffOut]:
    if not listable(role):
        log.warning("staff_role_not_listable", role=role)
        raise ApiError(422, "role_not_listable", "This role's members cannot be listed")
    if tenant_uid is not None:
        # one tenant: the caller's scope allows it or the answer is nobody (a tenant the caller
        # cannot see looks absent). A role of customer contacts is listed for a named tenant only.
        scope = TenantScope(
            everything=False,
            tenant_uids=frozenset({tenant_uid}) if scope.allows(tenant_uid) else frozenset(),
        )
    found = await StaffRepository().with_role(role, scope)
    log.info("staff_listed", role=role, count=len(found))
    return [StaffOut(user_id=s.user_uid, display_name=s.display_name, role=s.role) for s in found]
