"""Outbox actions: retry one that ended in ``dead_letter``.

``POST /outbox/{uid}/retry`` puts the action back in the queue with a clean attempt count. The
executor sends it again (the row keeps its idempotency key, so the work is done once). 404: no
such action. 409: it is not dead-lettered (only a dead letter is retried).
"""

from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends
from onboard_logging import get_logger
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import get_session
from app.errors import ApiError
from app.repository.outbox import OutboxRepository

log = get_logger(__name__)
router = APIRouter(tags=["outbox"])
Session = Annotated[AsyncSession, Depends(get_session)]


class Retried(BaseModel):
    action_id: uuid.UUID
    action_type: str
    status: str


@router.post("/outbox/{action_id}/retry", response_model=Retried)
async def retry_action(action_id: uuid.UUID, session: Session) -> Retried:
    repo = OutboxRepository(session)
    action = await repo.get(action_id)
    if action is None:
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
