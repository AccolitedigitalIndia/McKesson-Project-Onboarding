"""``GET /onboardings/{id}/milestones``: the handoff readiness of an onboarding.

The milestones each function (Credit, GPO enrollment, MDM account setup) needs are data
(the milestones of the case's workflow version, from the configurator-service): each names the
fact that says it was reached. Nothing about the case's progress is stored for this. The facts
are worked out from the case now, as the controller does, so the panel cannot disagree with the
case.

A function is ``not_started`` when no milestone is reached, ``complete`` when all are,
``in_progress``
otherwise. The next milestone of a function is the first one not reached (none, when complete).
404: no such onboarding, or one the caller's tenants may not see (the same answer).
"""

from __future__ import annotations

import time
import uuid
from typing import Annotated, Literal

from authz_core import trusted_service_for
from fastapi import APIRouter, Depends, Request
from mckesson_db.access import TenantScope
from mckesson_logging import get_logger
from pydantic import BaseModel
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession
from workflow_engine.rules import NoRules
from workflow_engine.snapshot import SnapshotError, parse_snapshot
from workflow_engine.steps import derive_steps

from app.callers import BFF_INTERNAL
from app.clients.onboarding_settings import read_settings
from app.config_client import current as current_catalog
from app.db import get_session
from app.deps import Actor, needs_any, required_scope
from app.errors import ApiError
from app.onboarding_settings_overlay import apply_onboarding_settings
from app.permissions import VIEW
from app.repository.intake import IntakeRepository
from app.repository.view import ViewRepository
from app.visibility import build_viewer, case_visible

log = get_logger(__name__)
router = APIRouter(tags=["milestones"])
Session = Annotated[AsyncSession, Depends(get_session)]
Scope = Annotated[TenantScope, Depends(required_scope)]


class MilestoneOut(BaseModel):
    key: str
    label: str
    done: bool
    next: bool  # the first milestone of its function that is not done


class FunctionOut(BaseModel):
    key: str
    label: str
    status: Literal["not_started", "in_progress", "complete"]
    done_count: int
    total: int
    milestones: list[MilestoneOut]


class HandoffReadiness(BaseModel):
    onboarding_id: uuid.UUID
    functions: list[FunctionOut]


@router.get(
    "/onboardings/{onboarding_id}/milestones",
    response_model=HandoffReadiness,
    dependencies=[Depends(needs_any(*VIEW))],
)
@trusted_service_for(BFF_INTERNAL)
async def handoff_readiness(
    onboarding_id: uuid.UUID,
    session: Session,
    scope: Scope,
    request: Request,
    person: Annotated[Actor | None, Depends(needs_any(*VIEW))],
) -> HandoffReadiness:
    started = time.perf_counter()
    owner = await IntakeRepository(session).owning_tenant_uid(onboarding_id)
    viewer = await build_viewer(session, person, scope)
    if (
        owner is None
        or not scope.allows(owner)
        or not await case_visible(session, onboarding_id, viewer)
    ):
        if owner is not None:
            log.info(
                "access_denied",
                category="security",
                outcome="denied",
                reason="case_not_visible",
                onboarding_id=str(onboarding_id),
            )
        raise ApiError(404, "onboarding_not_found", "No such onboarding")
    view = ViewRepository(session)
    try:
        snapshot = parse_snapshot(await view.snapshot_json(onboarding_id))
    except SnapshotError as exc:
        log.error("milestones_snapshot_invalid", onboarding_id=str(onboarding_id))
        raise ApiError(409, "snapshot_invalid", "The pinned snapshot is not valid") from exc
    # the facts as the controller works them out: with the current onboarding settings applied
    clients = getattr(request.app.state, "service_clients", None)
    if clients is not None:
        snapshot = apply_onboarding_settings(snapshot, await read_settings(clients.settings_source))
    loaded = await view.state(onboarding_id)
    facts = derive_steps(snapshot, loaded.state, NoRules()).facts
    version = (
        await session.execute(
            text("SELECT workflow_version_uid FROM runtime.onboarding_case WHERE uid = :c"),
            {"c": onboarding_id},
        )
    ).scalar_one()
    # in the order of the function, then of the milestone (the configurator-service sorts them)
    rows = [
        (m.function_key, m.function_label, m.milestone_key, m.label, m.fact_key)
        for m in await current_catalog().milestones_of_version(version)
    ]

    functions: dict[str, FunctionOut] = {}
    for function_key, function_label, key, label, fact_key in rows:
        fn = functions.setdefault(
            function_key,
            FunctionOut(
                key=function_key,
                label=function_label,
                status="not_started",
                done_count=0,
                total=0,
                milestones=[],
            ),
        )
        done = bool(facts.get(fact_key))
        fn.milestones.append(MilestoneOut(key=key, label=label, done=done, next=False))
        fn.total += 1
        fn.done_count += 1 if done else 0
    for fn in functions.values():
        fn.status = (
            "complete"
            if fn.done_count == fn.total
            else "in_progress"
            if fn.done_count
            else "not_started"
        )
        first_open = next((m for m in fn.milestones if not m.done), None)
        if first_open is not None:
            first_open.next = True
    log.info(
        "handoff_readiness_read",
        onboarding_id=str(onboarding_id),
        functions=len(functions),
        duration_ms=round((time.perf_counter() - started) * 1000),
    )
    return HandoffReadiness(onboarding_id=onboarding_id, functions=list(functions.values()))
