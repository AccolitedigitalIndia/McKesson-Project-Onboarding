"""The Workflow Runner: the page, and the read APIs behind it.

For local development and testing only (``WORKER_TEST_UI=true``). The page is a static file and
holds no secret: it asks for the service token and sends it with each call. Firing an event is
a plain ``POST /events`` from the page, so it goes through the same door as every other event.
"""

from __future__ import annotations

import uuid
from pathlib import Path
from typing import Annotated

from authz_core import public, trusted_service_for
from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import FileResponse, RedirectResponse
from mckesson_logging import get_logger
from sqlalchemy.ext.asyncio import AsyncSession

from app.adapters.simulated import has_a_hin
from app.callers import BFF_INTERNAL
from app.db import get_session
from app.deps import needs_any
from app.errors import ApiError
from app.permissions import RUNNER
from app.repository.view import ViewRepository
from app.runtime.scheduled import deliver_due
from app.temporal.client import load_labels, wake_case
from app.tenant_code import tenant_code_for
from app.testui import service
from app.testui.schemas import (
    EventType,
    InboxItem,
    MoveTime,
    OutboxItem,
    RuleSimulation,
    RuleSimulationIn,
    RuleTrace,
    SalesforceIdCheck,
    StartOptions,
    TenantCodePreview,
    WorkflowDetail,
    WorkflowItem,
)

STATIC = Path(__file__).parent / "static"

log = get_logger(__name__)

page = APIRouter(tags=["test-ui"], include_in_schema=False)
# The Runner raises any event and moves the clock: administrators and the wf_runner role only. The
# workflow definition is not here: /configurator needs configurator.access.
api = APIRouter(prefix="/test-ui/api", tags=["test-ui"], dependencies=[Depends(needs_any(*RUNNER))])

Session = Annotated[AsyncSession, Depends(get_session)]


@page.get("/wf-runner")
@public
async def index() -> FileResponse:
    return FileResponse(STATIC / "index.html", headers={"Cache-Control": "no-store"})


@page.get("/test-ui")
@public
async def old_address() -> RedirectResponse:
    """The page used to be here. A bookmark still works (the browser keeps ``#token=...``)."""
    return RedirectResponse("/wf-runner", status_code=307)


@api.get("/workflows", response_model=list[WorkflowItem])
@trusted_service_for(BFF_INTERNAL)
async def workflows(session: Session, trashed: bool = False) -> list[WorkflowItem]:
    """The onboardings, newest first. The ones in the trash only with ``?trashed=true``."""
    return await service.list_workflows(ViewRepository(session), trashed=trashed)


@api.get("/workflows/{onboarding_id}", response_model=WorkflowDetail)
@trusted_service_for(BFF_INTERNAL)
async def workflow(onboarding_id: uuid.UUID, session: Session, request: Request) -> WorkflowDetail:
    """Where the onboarding stands (each step) and which events it is waiting for."""
    detail = await service.workflow_detail(
        ViewRepository(session), onboarding_id, request.app.state.rules
    )
    detail.temporal_url = request.app.state.temporal_run_url(str(onboarding_id))
    return detail


@api.get("/workflows/{onboarding_id}/rules", response_model=RuleTrace)
@trusted_service_for(BFF_INTERNAL)
async def rules_trace(onboarding_id: uuid.UUID, session: Session, request: Request) -> RuleTrace:
    """What the rule engine decides for this onboarding now (``WORKER_RULES=engine``)."""
    return await service.rule_trace(ViewRepository(session), onboarding_id, request.app.state.rules)


@api.post("/workflows/{onboarding_id}/rules/simulate", response_model=RuleSimulation)
@trusted_service_for(BFF_INTERNAL)
async def rules_simulate(
    onboarding_id: uuid.UUID, body: RuleSimulationIn, session: Session, request: Request
) -> RuleSimulation:
    """Try other facts on this onboarding's rules (``WORKER_RULES=engine``): which documents would
    be asked for and why. Read only."""
    return await service.simulate_rules(
        ViewRepository(session), onboarding_id, request.app.state.rules, body
    )


@api.post("/workflows/{onboarding_id}/trash")
@trusted_service_for(BFF_INTERNAL)
async def trash(onboarding_id: uuid.UUID, session: Session) -> dict[str, bool]:
    """Move a cancelled onboarding to the trash: the list hides it, nothing is deleted.
    409 for a case that is not cancelled."""
    if await ViewRepository(session).workflow(onboarding_id) is None:
        raise ApiError(404, "onboarding_not_found", "No such onboarding")
    await service.set_trashed(session, onboarding_id, trash=True)
    return {"trashed": True}


@api.post("/workflows/{onboarding_id}/restore")
@trusted_service_for(BFF_INTERNAL)
async def restore(onboarding_id: uuid.UUID, session: Session) -> dict[str, bool]:
    """Take an onboarding out of the trash: the list shows it again."""
    if await ViewRepository(session).workflow(onboarding_id) is None:
        raise ApiError(404, "onboarding_not_found", "No such onboarding")
    await service.set_trashed(session, onboarding_id, trash=False)
    return {"trashed": False}


@api.post("/workflows/{onboarding_id}/move-time")
@trusted_service_for(BFF_INTERNAL)
async def move_time(
    onboarding_id: uuid.UUID, body: MoveTime, session: Session, request: Request
) -> dict[str, int]:
    """Dev only: pull this onboarding's scheduled events ``days`` days closer, then deliver the ones
    that are due, so a reminder or an expiry can be seen without waiting. They arrive through the
    event door like any other event, and the controller responds."""
    if await ViewRepository(session).workflow(onboarding_id) is None:
        raise ApiError(404, "onboarding_not_found", "No such onboarding")
    moved = await service.move_time(session, onboarding_id, body.days)  # commits
    delivered = await deliver_due(
        request.app.state.session_factory, request.app.state.action_factory, case_uid=onboarding_id
    )
    client = request.app.state.temporal_client
    if client is not None and moved:
        # the workflow keeps a timer for each event at its old time: have it look again now
        try:
            labels = await load_labels(request.app.state.session_factory, str(onboarding_id))
            await wake_case(client, request.app.state.temporal_settings, str(onboarding_id), labels)
        except Exception as exc:
            # the move is committed: report it, the bridge's next pass wakes the case
            log.warning(
                "workflow_wake_failed",
                case_uid=str(onboarding_id),
                error_type=type(exc).__name__,
            )
    return {"events_moved": moved, "events_delivered": delivered}


@api.get("/event-types", response_model=list[EventType])
@trusted_service_for(BFF_INTERNAL)
async def event_types(session: Session) -> list[EventType]:
    """Every event type, with the statuses it takes and the actions it runs before it is stored."""
    return await service.list_event_types(ViewRepository(session))


@api.get("/start-options", response_model=StartOptions)
@trusted_service_for(BFF_INTERNAL)
async def start_options(session: Session) -> StartOptions:
    """What the page needs to start an onboarding: the start event type and the customer types."""
    return await service.start_options(ViewRepository(session))


@api.get("/salesforce-id", response_model=SalesforceIdCheck)
@trusted_service_for(BFF_INTERNAL)
async def salesforce_id(
    id: Annotated[str, Query(min_length=1, max_length=100)], session: Session
) -> SalesforceIdCheck:
    """Who holds this Salesforce Account id: a customer, an account of an onboarding, or nobody.
    For the start panel, so a duplicate is seen before the event is fired."""
    return await service.salesforce_id_check(ViewRepository(session), id.strip())


@api.get("/tenant-code", response_model=TenantCodePreview)
@trusted_service_for(BFF_INTERNAL)
async def tenant_code(
    opportunity_id: Annotated[str, Query(min_length=1, max_length=200)],
    code: Annotated[str | None, Query()] = None,
) -> TenantCodePreview:
    """The tenant code an opportunity id will get, and whether the simulated HIBCC finds a HIN
    for it (an odd last digit). For the start panel: the outcome before the event is fired. A code
    the person typed is used as it is; without one, the code the opportunity id gets."""
    code = code or tenant_code_for(opportunity_id.strip())
    return TenantCodePreview(
        opportunity_id=opportunity_id.strip(),
        tenant_code=code,
        simulated_hibcc_finds_a_hin=has_a_hin(code),
    )


@api.get("/outbox", response_model=list[OutboxItem])
@trusted_service_for(BFF_INTERNAL)
async def outbox(
    session: Session, onboarding_id: Annotated[uuid.UUID | None, Query()] = None
) -> list[OutboxItem]:
    """The latest actions the controller queued, all or for one onboarding."""
    return await service.list_outbox(ViewRepository(session), onboarding_id)


@api.get("/inbox", response_model=list[InboxItem])
@trusted_service_for(BFF_INTERNAL)
async def inbox(
    session: Session, onboarding_id: Annotated[uuid.UUID | None, Query()] = None
) -> list[InboxItem]:
    """The latest events received, all or for one onboarding."""
    return await service.list_inbox(ViewRepository(session), onboarding_id)
