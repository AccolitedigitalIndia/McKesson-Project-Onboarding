"""Outbox actions: retry one that ended in ``dead_letter``.

``POST /outbox/{uid}/retry`` puts the action back in the queue with a clean attempt count. The
executor sends it again (the row keeps its idempotency key, so the work is done once). 404: no
such action, or one on a case the caller may not see (``app.visibility``). 409: it is not
dead-lettered (only a dead letter is retried), or its case is cancelled or complete. The case's
workflow is woken after the commit, so it runs the action now.
"""

from __future__ import annotations

import uuid
from typing import Annotated

from authz_core import trusted_service_for
from fastapi import APIRouter, Depends, Request
from mckesson_db.access import TenantScope
from mckesson_logging import get_logger
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from app.callers import BFF_INTERNAL
from app.db import get_session
from app.deps import Actor, needs_any, required_scope
from app.errors import ApiError
from app.executor.outbox import CLOSED_STATUSES
from app.permissions import RETRY
from app.repository.intake import IntakeRepository
from app.repository.outbox import OutboxRepository
from app.temporal.wake import wake_after_commit
from app.visibility import build_viewer, case_visible

log = get_logger(__name__)
router = APIRouter(tags=["outbox"])
Session = Annotated[AsyncSession, Depends(get_session)]
Scope = Annotated[TenantScope, Depends(required_scope)]


class Retried(BaseModel):
    action_id: uuid.UUID
    action_type: str
    status: str


@router.post("/outbox/{action_id}/retry", response_model=Retried)
@trusted_service_for(BFF_INTERNAL)
async def retry_action(
    action_id: uuid.UUID,
    request: Request,
    session: Session,
    scope: Scope,
    person: Annotated[Actor | None, Depends(needs_any(*RETRY))],
) -> Retried:
    repo = OutboxRepository(session)
    action = await repo.get(action_id)
    owner = (
        await IntakeRepository(session).owning_tenant_uid(action.onboarding_case_uid)
        if action
        else None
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
    # a department team lead holds task.reassign: they may retry only the actions of a case they
    # may see (a case with, or once with, a task of their department), not any case of the tenant
    viewer = await build_viewer(session, person, scope)
    if not await case_visible(session, action.onboarding_case_uid, viewer):
        log.info(
            "access_denied",
            category="security",
            outcome="denied",
            reason="case_not_visible",
            outbox_uid=str(action_id),
        )
        raise ApiError(404, "action_not_found", "No such action")
    if action.status != "dead_letter":
        raise ApiError(409, "action_not_dead_letter", f"The action is {action.status}")
    if await repo.case_status(action.onboarding_case_uid) in CLOSED_STATUSES:
        log.info(
            "outbox_retry_refused",
            category="business",
            outcome="denied",
            reason="case_closed",
            outbox_uid=str(action_id),
            onboarding_case_uid=str(action.onboarding_case_uid),
        )
        raise ApiError(409, "case_closed", "The case is closed: its actions are not retried")
    await repo.requeue(action_id)
    await session.commit()
    await wake_after_commit(request.app.state, action.onboarding_case_uid)
    log.info(
        "outbox_action_requeued",
        outbox_uid=str(action_id),
        onboarding_case_uid=str(action.onboarding_case_uid),
        action_type=action.action_type,
    )
    return Retried(action_id=action_id, action_type=action.action_type, status="pending")
