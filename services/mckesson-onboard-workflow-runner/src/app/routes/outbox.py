"""Outbox actions: retry one that ended in ``dead_letter``.

``POST /outbox/{uid}/retry`` puts the action back in the queue with a clean attempt count. The
executor sends it again (the row keeps its idempotency key, so the work is done once). 404: no
such action. 409: it is not dead-lettered (only a dead letter is retried).
"""

from __future__ import annotations

import uuid
from typing import Annotated

from authz_core import trusted_service_for
from fastapi import APIRouter, Depends
from mckesson_db.access import TenantScope
from mckesson_logging import get_logger
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from app.callers import BFF_INTERNAL
from app.db import get_session
from app.deps import needs_any, required_scope
from app.errors import ApiError
from app.permissions import RETRY
from app.repository.intake import IntakeRepository
from app.repository.outbox import OutboxRepository

log = get_logger(__name__)
router = APIRouter(tags=["outbox"])
Session = Annotated[AsyncSession, Depends(get_session)]
Scope = Annotated[TenantScope, Depends(required_scope)]


class Retried(BaseModel):
    action_id: uuid.UUID
    action_type: str
    status: str


@router.post(
    "/outbox/{action_id}/retry",
    response_model=Retried,
    dependencies=[Depends(needs_any(*RETRY))],
)
@trusted_service_for(BFF_INTERNAL)
async def retry_action(action_id: uuid.UUID, session: Session, scope: Scope) -> Retried:
    repo = OutboxRepository(session)
    action = await repo.get(action_id)
    owner = (
        await IntakeRepository(session).case_owner(action.onboarding_case_uid) if action else None
    )
    if action is None or owner is None or not scope.allows(owner):
        # the same answer for an action that is not there and one the caller's tenants may not see
        if action is not None:
            log.info(
                "access_denied",
                category="security",
                outcome="denied",
                reason="action_out_of_scope",
                outbox_uid=str(action_id),
            )
        raise ApiError(404, "action_not_found", "No such action")
    if action.status != "dead_letter":
        raise ApiError(409, "action_not_dead_letter", f"The action is {action.status}")
    await repo.requeue(action_id)
    await session.commit()
    log.info(
        "outbox_action_requeued",
        outbox_uid=str(action_id),
        onboarding_case_uid=str(action.onboarding_case_uid),
        action_type=action.action_type,
    )
    return Retried(action_id=action_id, action_type=action.action_type, status="pending")
