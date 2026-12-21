"""The Workflow Test Console APIs: the read views of the onboardings and the dev controls.

For local development and testing only (``WORKER_CONSOLE_API=true``, see ``app.config``). They
are the APIs a console page calls through the staff BFF (``/wfr/...``); the page itself is not
here. Firing an event is a plain ``POST /events``, so it goes through the same door as every other
event.
"""

from __future__ import annotations

import uuid
from typing import Annotated

from authz_core import trusted_service_for
from fastapi import APIRouter, Depends, Header, Query, Request
from mckesson_db.access import TenantScope, tenant_scope
from mckesson_logging import get_logger
from sqlalchemy.ext.asyncio import AsyncSession

from app.adapters.simulated import has_a_hin
from app.callers import BFF_INTERNAL
from app.console import service
from app.console.schemas import (
    CustomerNameCheck,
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
from app.db import get_session
from app.deps import Actor, needs_any, parse_scope
from app.errors import ApiError
from app.permissions import RUNNER
from app.repository.view import ViewRepository
from app.runtime.scheduled import deliver_due
from app.temporal.client import load_labels, wake_case
from app.tenant_code import tenant_code_for

log = get_logger(__name__)

# The Runner raises any event and moves the clock: administrators and the wf_runner role only. The
# workflow definition is not here: /configurator needs configurator.access.
runner_actor = needs_any(*RUNNER)  # one callable: the router and ``console_scope`` share its run
api = APIRouter(tags=["console"], dependencies=[Depends(runner_actor)])

Session = Annotated[AsyncSession, Depends(get_session)]


async def console_scope(
    actor: Annotated[Actor | None, Depends(runner_actor)],
    x_tenant_scope: Annotated[str | None, Header()] = None,
) -> TenantScope:
    """Which tenants' cases the console may show (ADR-0008): what the staff BFF sends in
    ``X-Tenant-Scope`` (the person's tenants, read from the database on every call). No header is
    EMPTY (nothing), never everything. The one exception is the local Runner, which has no sign-in
    and no tenants (``needs_any`` lets that actor in only with ``ENVIRONMENT=local``): it sees
    everything it made."""
    if x_tenant_scope is not None:
        return parse_scope(x_tenant_scope)
    if actor is not None and actor.dev:
        return TenantScope(everything=True, tenant_uids=frozenset())
    return tenant_scope([])


Scope = Annotated[TenantScope, Depends(console_scope)]


async def _visible(repo: ViewRepository, onboarding_id: uuid.UUID, scope: TenantScope) -> None:
    """404 for a case that does not exist or that the caller's tenants do not own."""
    if not await repo.visible(onboarding_id, scope):
        raise ApiError(404, "onboarding_not_found", "No such onboarding")


# Note: the runner owns the cases today. If a separate case service takes them over, /cases moves
# there and this route goes through it.
@api.get("/cases", response_model=list[WorkflowItem])
@trusted_service_for(BFF_INTERNAL)
async def workflows(session: Session, scope: Scope, trashed: bool = False) -> list[WorkflowItem]:
    """The onboardings of the caller's tenants, newest first. The ones in the trash only with
    ``?trashed=true``."""
    return await service.list_workflows(ViewRepository(session), trashed=trashed, scope=scope)


@api.get("/cases/{onboarding_id}", response_model=WorkflowDetail)
@trusted_service_for(BFF_INTERNAL)
async def workflow(
    onboarding_id: uuid.UUID, session: Session, request: Request, scope: Scope
) -> WorkflowDetail:
    """Where the onboarding stands (each step) and which events it is waiting for."""
    detail = await service.workflow_detail(
        ViewRepository(session), onboarding_id, request.app.state.rules, scope=scope
    )
    detail.temporal_url = request.app.state.temporal_run_url(str(onboarding_id))
    return detail


@api.get("/cases/{onboarding_id}/rules", response_model=RuleTrace)
@trusted_service_for(BFF_INTERNAL)
async def rules_trace(
    onboarding_id: uuid.UUID, session: Session, request: Request, scope: Scope
) -> RuleTrace:
    """What the rule engine decides for this onboarding now (``WORKER_RULES=engine``)."""
    return await service.rule_trace(
        ViewRepository(session), onboarding_id, request.app.state.rules, scope
    )


@api.post("/cases/{onboarding_id}/rules/simulate", response_model=RuleSimulation)
@trusted_service_for(BFF_INTERNAL)
async def rules_simulate(
    onboarding_id: uuid.UUID,
    body: RuleSimulationIn,
    session: Session,
    request: Request,
    scope: Scope,
) -> RuleSimulation:
    """Try other facts on this onboarding's rules (``WORKER_RULES=engine``): which documents would
    be asked for and why. Read only."""
    return await service.simulate_rules(
        ViewRepository(session), onboarding_id, request.app.state.rules, body, scope
    )


@api.post("/cases/{onboarding_id}/trash")
@trusted_service_for(BFF_INTERNAL)
async def trash(onboarding_id: uuid.UUID, session: Session, scope: Scope) -> dict[str, bool]:
    """Move a cancelled onboarding to the trash: the list hides it, nothing is deleted.
    409 for a case that is not cancelled."""
    await _visible(ViewRepository(session), onboarding_id, scope)
    await service.set_trashed(session, onboarding_id, trash=True)
    return {"trashed": True}


@api.post("/cases/{onboarding_id}/restore")
@trusted_service_for(BFF_INTERNAL)
async def restore(onboarding_id: uuid.UUID, session: Session, scope: Scope) -> dict[str, bool]:
    """Take an onboarding out of the trash: the list shows it again."""
    await _visible(ViewRepository(session), onboarding_id, scope)
    await service.set_trashed(session, onboarding_id, trash=False)
    return {"trashed": False}


@api.post("/cases/{onboarding_id}/move-time")
@trusted_service_for(BFF_INTERNAL)
async def move_time(
    onboarding_id: uuid.UUID, body: MoveTime, session: Session, request: Request, scope: Scope
) -> dict[str, int]:
    """Dev only: pull this onboarding's scheduled events ``days`` days closer, then deliver the ones
    that are due, so a reminder or an expiry can be seen without waiting. They arrive through the
    event door like any other event, and the controller responds."""
    await _visible(ViewRepository(session), onboarding_id, scope)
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
    id: Annotated[str, Query(min_length=1, max_length=100)], session: Session, scope: Scope
) -> SalesforceIdCheck:
    """Who holds this Salesforce Account id: a customer, an account of an onboarding, or nobody.
    For the start panel, so a duplicate is seen before the event is fired."""
    return await service.salesforce_id_check(ViewRepository(session), id.strip(), scope=scope)


@api.get("/customer-name", response_model=CustomerNameCheck)
@trusted_service_for(BFF_INTERNAL)
async def customer_name(
    name: Annotated[str, Query(min_length=1, max_length=200)],
) -> CustomerNameCheck:
    """Whether a customer already has this name (case and edge spaces ignored). For the start
    panel, so a duplicate is seen before the event is fired. Only the bare ``taken`` leaves the
    tenant, and only for a name: there is no code to probe."""
    name = name.strip()
    if not name:
        raise ApiError(422, "name_required", "A customer name is required")
    return CustomerNameCheck(name=name, taken=await service.customer_name_taken(name))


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
    session: Session, scope: Scope, onboarding_id: Annotated[uuid.UUID | None, Query()] = None
) -> list[OutboxItem]:
    """The latest actions the controller queued, all or for one onboarding (of the caller's
    tenants)."""
    repo = ViewRepository(session)
    if onboarding_id is not None:
        await _visible(repo, onboarding_id, scope)
    return await service.list_outbox(repo, onboarding_id, scope)


@api.get("/inbox", response_model=list[InboxItem])
@trusted_service_for(BFF_INTERNAL)
async def inbox(
    session: Session, scope: Scope, onboarding_id: Annotated[uuid.UUID | None, Query()] = None
) -> list[InboxItem]:
    """The latest events received, all or for one onboarding (of the caller's tenants)."""
    repo = ViewRepository(session)
    if onboarding_id is not None:
        await _visible(repo, onboarding_id, scope)
    return await service.list_inbox(repo, onboarding_id, scope)
