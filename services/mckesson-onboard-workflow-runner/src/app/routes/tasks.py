"""Tasks: list them, and approve one.

``POST /tasks/{uid}/approve`` completes the task with the outcome ``approved`` and, if the task
names a completion event (``on_complete`` of its ``create_task`` action), raises that event through
the same door as every event (``accept_event``): the event type with ``status = approved``, the
onboarding as its subject, the person as its ``actor``. So approving the contact-approval task is
what ``command_center.contact.decided`` is, and the existing decision path does the rest. The task
and the event are saved together or not at all.
"""

from __future__ import annotations

import time
import uuid
from collections.abc import Awaitable, Callable
from datetime import datetime
from typing import Annotated, Any

from audit_core import audited
from authz_core import trusted_service_for
from fastapi import APIRouter, Depends, Query, Request
from mckesson_db.access import TenantScope, owner_pool_tenants
from mckesson_db.departments import department_of, specialist_role, team_lead_role
from mckesson_db.permission_matrix import EXTERNAL_ROLES, VIEW_ALL_IN_TENANT
from mckesson_logging import AccessDenied, get_logger
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.adapters.base import ADAPTER_ROLE, AdapterContext
from app.adapters.factory import default_adapters
from app.callers import BFF_INTERNAL
from app.clients import ServiceClients, ServiceUnavailable
from app.clients.user_service import StaffInTenant, staff_in_pool
from app.db import get_session
from app.deps import Actor, needs_any, required_scope
from app.errors import ApiError
from app.executor.base import PermanentFailure
from app.executor.senders.task import OPEN_QUESTION_KEY
from app.permissions import ACT, ANSWER_EVENT_PERMISSION, RUNNER, VIEW
from app.repository.intake import IntakeRepository
from app.repository.staff import StaffRepository
from app.repository.tasks import OPEN_STATUSES, TaskRepository, TaskRow
from app.roles import LISTABLE_PREFIXES
from app.runtime.actions import ActionFactory
from app.runtime.intake import accept_event
from app.schemas import EventAccepted, EventIn, Subject
from app.visibility import Viewer, build_viewer

log = get_logger(__name__)
router = APIRouter(tags=["tasks"])

OUTCOME_APPROVED = "approved"
Session = Annotated[AsyncSession, Depends(get_session)]
Scope = Annotated[TenantScope, Depends(required_scope)]


# One plain read of the columns the record keeps: no call to the configurator or the user-service
# (``TaskRepository.get`` makes them), so the audit read cannot fail on another service after the
# change is made, and it is the database's current answer (no object kept by the session).
_AUDIT_SELECT = (
    "SELECT t.uid, t.onboarding_case_uid, c.owning_tenant_uid AS tenant_uid, t.status, t.outcome, "
    "t.for_role, t.for_user_uid, t.task_type, t.completion_event_type, t.completion_event_status "
    "FROM runtime.task t JOIN runtime.onboarding_case c ON c.uid = t.onboarding_case_uid "
)


async def load_task_for_audit(session: AsyncSession, task_id: uuid.UUID) -> dict[str, Any] | None:
    """The part of a task its audit record keeps (MPL-1184): who has it, where it stands and the
    case it belongs to. Not the title, the context or a name: those may hold personal data."""
    row = (
        (
            await session.execute(
                text(_AUDIT_SELECT + "WHERE t.uid = :u"),
                {"u": task_id},
            )
        )
        .mappings()
        .first()
    )
    return None if row is None else dict(row)


def audited_task(
    action: str,
) -> Callable[[Callable[..., Awaitable[Any]]], Callable[..., Awaitable[Any]]]:
    """``@audited`` for a task route: the case is the record's ``case_ref``."""
    return audited(
        entity="task",
        action=action,
        load=load_task_for_audit,
        session=get_session,
        entity_uid="task_id",
        case_ref="onboarding_case_uid",
        tenant_uid="tenant_uid",
    )


class AnswerOption(BaseModel):
    status: str
    label: str
    ask_identifiers: list[str] = Field(default_factory=list)  # numbers to type in for this answer
    requires_note: bool = False  # the person must give a text (the reason for ending the case)
    ask_values: list[str] = Field(default_factory=list)  # data fields to type in for this answer
    ask_owner: bool = False  # the person names the user who owns the case
    owner_role: str | None = None  # the role that user must hold (the list to pick from)
    # the result field the person may give the data received from the system for (a lookup)
    ask_data: str | None = None
    # The event the workflow raises with this answer, when the workflow named it (the staff app
    # needs it to ask for the permission an answer such as the release also takes).
    event: str | None = None


class TaskOut(BaseModel):
    task_id: uuid.UUID
    onboarding_id: uuid.UUID
    opportunity_id: str
    step: str | None
    # who the task is for: a role key, and "internal" or "external"
    role: str | None = None
    user_type: str | None = None
    # the person it was given to (round robin), when there is one: then it is theirs
    assigned_to: uuid.UUID | None = None
    assigned_to_name: str | None = None
    # True for a task that stands in for an outside system (it is for ``ADAPTER_ROLE``): not a
    # workflow task. In production the system answers by itself and none exist.
    simulated: bool = False
    title: str
    context: dict[str, Any]
    open_question: str | None = None  # what is not decided about this task: a red alert
    status: str
    priority: int
    due_at: datetime | None
    completion_event_type: str | None
    asks_identifiers: list[str] = Field(default_factory=list)  # identifier types to type in
    asks_values: list[str] = Field(default_factory=list)  # data fields to type in
    # A task that stands in for an outside system: the answers to choose from (see ``HumanTask``).
    answer_options: list[AnswerOption] = Field(default_factory=list)
    outcome: str | None
    completed_by: str | None
    completed_at: datetime | None
    created_at: datetime
    # The kind of task (config.task_type) and how often the team lead was alerted that it waits
    # unassigned (0: not yet).
    task_type: str | None = None
    unassigned_alert_count: int = 0
    unassigned_alert_at: datetime | None = None
    # the note written when the task was completed (an override reason, a cancel's words)
    note: str | None = None


class ApproveIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    actor: str = Field(min_length=1, max_length=200)  # who approves, as the source names them
    note: str | None = Field(default=None, min_length=1, max_length=1000)
    # what the completion event carries, when it records identifiers (the HIN HIBCC issued)
    identifiers: dict[str, str] = Field(default_factory=dict)
    # and the values it records (the SAP account number master data entered)
    values: dict[str, Any] = Field(default_factory=dict)
    # the answer chosen, for a task that stands in for an outside system (``answer_options``)
    answer: str | None = Field(default=None, min_length=1, max_length=60)
    # the user who becomes the owner of the case, for a task whose event has ``assign_owner``
    owner_user_uid: uuid.UUID | None = None


class Approved(BaseModel):
    task: TaskOut
    event: EventAccepted | None  # the completion event, if the task names one


async def _asks(session: AsyncSession, event_type: str | None) -> list[str]:
    """The identifier types the task's completion event records, for the person to type in."""
    if not event_type:
        return []
    repo = IntakeRepository(session)
    definition = await repo.definition(event_type)
    if definition is None:
        return []
    asks: list[str] = []
    for action in await repo.prerequisite_actions(definition.uid):
        if action.action_type == "record_identifier":
            asks += [str(t) for t in action.params.get("types") or []]
    return asks


async def _asks_values(session: AsyncSession, event_type: str | None) -> list[str]:
    """The data fields the task's completion event records, for the person to type in."""
    if not event_type:
        return []
    repo = IntakeRepository(session)
    definition = await repo.definition(event_type)
    if definition is None:
        return []
    asks: list[str] = []
    for action in await repo.prerequisite_actions(definition.uid):
        if action.action_type == "record_values":
            asks += [str(f) for f in action.params.get("fields") or []]
    return asks


async def _options(session: AsyncSession, t: TaskRow) -> list[dict[str, Any]]:
    """The answers a person may give, for a task that stands in for an outside system.

    Nothing is stored for them: the task points at the adapter call that made it, and the answers
    are what that operation's ``human_task`` says (hard-coded in the adapter). A task made any
    other way has none.
    """
    if t.answers:  # the workflow named them (retry, ignore ...)
        return list(t.answers)
    if t.for_role != ADAPTER_ROLE or t.outbox_action_uid is None:
        return []  # every other task: nothing to look up, so a live system pays nothing for this
    call = await TaskRepository(session).adapter_call_of(t.outbox_action_uid)
    if call is None:
        return []
    try:
        operation = _OPERATIONS.create(*call)
    except PermanentFailure:
        return []
    human = operation.human_task(AdapterContext(t.tenant_uid, "", t.onboarding_case_uid))
    return [] if human is None else list(human.answer()["options"])


# The operations by key, for ``human_task`` only: no client is called to build an answer list.
_OPERATIONS = default_adapters("simulated", ServiceClients.unconnected())


def _out(
    t: TaskRow,
    asks: list[str] | None = None,
    asks_values: list[str] | None = None,
    options: list[dict[str, Any]] | None = None,
) -> TaskOut:
    # a task that offers answers asks for nothing else: its answer decides what the event records
    answers = [
        AnswerOption(
            status=str(o["status"]),
            label=str(o.get("label") or o["status"]),
            ask_identifiers=[str(i) for i in o.get("ask_identifiers") or []],
            requires_note=bool(o.get("requires_note")),
            ask_values=[str(f) for f in o.get("ask_values") or []],
            ask_owner=bool(o.get("ask_owner")),
            owner_role=str(o["owner_role"]) if o.get("owner_role") else None,
            ask_data=str(o["ask_data"]) if o.get("ask_data") else None,
            event=str(o["event"]) if o.get("event") else None,
        )
        for o in options or []
    ]
    return TaskOut(
        answer_options=answers,
        asks_identifiers=[] if answers else asks or [],
        asks_values=[] if answers else asks_values or [],
        task_id=t.uid,
        onboarding_id=t.onboarding_case_uid,
        opportunity_id=t.opportunity_id,
        step=t.step_code,
        role=t.for_role,
        user_type=t.for_user_type,
        assigned_to=t.for_user_uid,
        assigned_to_name=t.for_user_name,
        simulated=t.for_role == ADAPTER_ROLE,
        title=t.title,
        context={k: v for k, v in t.context.items() if k != OPEN_QUESTION_KEY},
        open_question=t.context.get(OPEN_QUESTION_KEY),
        status=t.status,
        priority=t.priority,
        due_at=t.due_at,
        completion_event_type=t.completion_event_type,
        outcome=t.outcome,
        completed_by=t.completed_by,
        completed_at=t.completed_at,
        created_at=t.created_at,
        task_type=t.task_type,
        unassigned_alert_count=t.unassigned_alert_count,
        unassigned_alert_at=t.unassigned_alert_at,
        note=t.completion_note,
    )


@router.get("/tasks", response_model=list[TaskOut])
@trusted_service_for(BFF_INTERNAL)
async def list_tasks(
    session: Session,
    scope: Scope,
    person: Annotated[Actor | None, Depends(needs_any(*VIEW))],
    onboarding_id: Annotated[uuid.UUID | None, Query()] = None,
    status: Annotated[str | None, Query(pattern="^(open|in_progress|done|cancelled)$")] = "open",
    assigned_to: Annotated[uuid.UUID | None, Query()] = None,
    limit: Annotated[int, Query(ge=1, le=500)] = 100,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> list[TaskOut]:
    """Tasks, highest priority first, one page of ``limit`` (default 100, at most 500) from
    ``offset``: a full page means there may be more, so ask for the next one. ``status`` is
    ``open`` (open or in progress) by default.
    ``assigned_to`` keeps only the tasks given to that person (round robin, or the department's
    team lead, gives a task to one person: ``TaskOut.assigned_to``). Only the tasks of cases the
    caller's tenants own (``X-Tenant-Scope``, ADR-0008; no scope, none), narrowed by the caller's
    roles: see ``app.visibility`` (a department specialist sees only the tasks given to them, the
    department's team lead all of the department's tasks)."""
    viewer = await build_viewer(session, person, scope)
    found = await TaskRepository(session).find(
        onboarding_id, status, viewer, limit=limit, assigned_to=assigned_to, offset=offset
    )
    if len(found) == limit:
        log.info("task_list_page_full", limit=limit, offset=offset)
    return [
        _out(
            t,
            await _asks(session, t.completion_event_type),
            await _asks_values(session, t.completion_event_type),
            await _options(session, t),
        )
        for t in found
    ]


# Who may complete a task, on top of the route's permission and of seeing it:
# * a task given to one person (round robin: ``for_user_uid``) is that person's; a task given to no
#   one is for the people who hold its role;
# * someone who may reassign tasks can complete it for them: the lead of the task's department, or a
#   person who sees every case of the tenant (the Onboarding Team Lead);
# * the owner of the case may complete a task of a customer role for the customer (not a task of
#   a staff role);
# * a task that stands in for an outside system (``ADAPTER_ROLE``) has no holder: no role check;
# * the local Runner (no person), and an operator of the Workflow Test Console where it is on (they
#   may already raise any event through ``POST /events``), are not held to these rules.
REASSIGN_PERMISSION = "task.reassign"


def _is_console_operator(request: Request, person: Actor) -> bool:
    return bool(request.app.state.console_api_enabled and person.permissions.intersection(RUNNER))


def _refuse_answer(task: TaskRow, person: Actor, reason: str) -> AccessDenied:
    log.info(
        "access_denied",
        category="security",
        outcome="denied",
        reason=reason,
        task_id=str(task.uid),
        user_id=str(person.uid),
    )
    return AccessDenied(reason=reason, logged=True)


def _is_customer_role(role: str | None) -> bool:
    return role is not None and (role in EXTERNAL_ROLES or role.startswith(LISTABLE_PREFIXES))


def _check_may_complete(task: TaskRow, person: Actor, viewer: Viewer) -> None:
    if task.for_user_uid is None:
        if task.for_role == ADAPTER_ROLE or task.for_role in viewer.roles:
            return
        reason = "task_role_not_held"
    else:
        if person.uid == task.for_user_uid:
            return
        reason = "task_assigned_to_someone_else"
    if person.uid == task.case_owner_uid and _is_customer_role(task.for_role):
        return
    if REASSIGN_PERMISSION in person.permissions and (
        VIEW_ALL_IN_TENANT in person.permissions
        or department_of(task.for_role) in viewer.lead_departments
    ):
        return
    raise _refuse_answer(task, person, reason)


def _check_event_permission(task: TaskRow, person: Actor, event_type: str | None) -> None:
    needed = ANSWER_EVENT_PERMISSION.get(event_type or "")
    if needed is not None and needed not in person.permissions:
        raise _refuse_answer(task, person, "answer_permission_missing")


async def owner_in_pool(
    users: Any,
    case_tenant: uuid.UUID,
    assigner: TenantScope,
    owner: uuid.UUID,
    role: str,
) -> StaffInTenant | None:
    """What user-service says about ``owner`` in the pool the assigner may pick from: the case's
    own tenant first, then (a McKesson assigner only) the McKesson tenant. A Provider Solutions or
    SES lead never reaches a McKesson-tenant specialist (``owner_pool_tenants``)."""
    pool = sorted(owner_pool_tenants(case_tenant, assigner), key=lambda t: t != case_tenant)
    return await staff_in_pool(users, pool, owner, role)


@router.post("/tasks/{task_id}/approve", response_model=Approved)
@trusted_service_for(BFF_INTERNAL)
@audited_task("approve")
async def approve_task(
    task_id: uuid.UUID,
    body: ApproveIn,
    request: Request,
    session: Session,
    scope: Scope,
    person: Annotated[Actor | None, Depends(needs_any(*ACT))],
) -> Approved:
    """Approve a task. 404: no such task, or one the caller's tenants may not see (the same answer,
    so another tenant's task is not revealed). 409: it is already done or cancelled. Anything the
    completion event is refused for (an event type that does not take ``approved``) refuses the
    approval too, and nothing is kept."""
    # who approved: the signed-in person, never what the body says (the local Runner has none)
    approver = person.name if person is not None and person.name else body.actor
    repo = TaskRepository(session)
    # Everything that asks another service (who holds the owner's role, the viewer's roles) is
    # checked on an unlocked read; the row is locked only afterwards, to close the task once.
    task = await repo.get(task_id)
    viewer = await build_viewer(session, person, scope)
    if (
        task is None
        or task.owning_tenant_uid is None
        or not scope.allows(task.owning_tenant_uid)
        or not await repo.is_visible(task_id, viewer)
    ):
        if task is not None:
            log.info(
                "access_denied",
                category="security",
                outcome="denied",
                reason="task_not_visible",
                task_id=str(task_id),
            )
        raise ApiError(404, "task_not_found", "No such task")
    if task.status not in OPEN_STATUSES:
        raise ApiError(409, "task_not_open", f"The task is already {task.status}")
    # the local Runner and a console operator are not held to the task's role (see above)
    held_to_rules = (
        person is not None and person.uid is not None and not _is_console_operator(request, person)
    )
    if person is not None and held_to_rules:
        _check_may_complete(task, person, viewer)
    options = await _options(session, task)
    chosen: dict[str, Any] | None = None
    if options:
        # a task that stands in for an outside system: the person chooses the answer, and the
        # answer is what the event is raised with (nothing in a workflow definition says so)
        if body.answer is None:
            raise ApiError(422, "answer_required", "This task needs an answer")
        chosen = next((o for o in options if o.get("status") == body.answer), None)
        if chosen is None:
            allowed = ", ".join(str(o.get("status")) for o in options)
            raise ApiError(422, "unknown_answer", f"The answer must be one of: {allowed}")
    elif body.answer is not None:
        raise ApiError(422, "answer_not_expected", "This task has no answers to choose from")
    # A choice the workflow named may raise an event of its own, or none (it only closes the task).
    event_type = task.completion_event_type
    if chosen is not None and task.answers:
        event_type = chosen.get("event")
    if person is not None and held_to_rules:
        _check_event_permission(task, person, event_type)
    if chosen is not None:
        if chosen.get("requires_note") and not (body.note and body.note.strip()):
            raise ApiError(422, "note_required", "This answer needs a text giving the reason")
        if chosen.get("ask_owner") and body.owner_user_uid is None:
            raise ApiError(422, "owner_required", "This answer needs the user who owns the case")
        if chosen.get("ask_owner") and chosen.get("owner_role"):
            # the owner works the case, so belongs to the case's own tenant (a McKesson-tenant
            # assigner may also pick from the McKesson tenant: ``owner_pool_tenants``); user-service
            # answers, the same as when the assignment itself runs
            clients: ServiceClients = request.app.state.service_clients
            owner_uid = body.owner_user_uid
            try:
                staff = (
                    await owner_in_pool(
                        clients.users,
                        task.owning_tenant_uid,
                        scope,
                        owner_uid,
                        str(chosen["owner_role"]),
                    )
                    if owner_uid is not None
                    else None
                )
            except ServiceUnavailable as exc:  # the user-service is away: 503, the person retries
                raise exc.to_api_error() from None
            if staff is None or not staff.may_own(str(chosen["owner_role"])):
                log.warning(
                    "owner_refused",
                    task_id=str(task_id),
                    owner_user_uid=str(owner_uid),
                    reason="role_not_held",
                )
                raise ApiError(
                    422, "owner_not_allowed", f"The owner must hold the role {chosen['owner_role']}"
                )
        absent = [f for f in chosen.get("ask_values") or [] if body.values.get(f) in (None, "")]
        if absent:
            raise ApiError(422, "answer_needs_value", f"This answer needs: {', '.join(absent)}")
        missing = [i for i in chosen.get("ask_identifiers") or [] if not body.identifiers.get(i)]
        if missing:
            raise ApiError(
                422, "answer_needs_identifier", f"This answer needs: {', '.join(missing)}"
            )
    # Now the row is locked (the step's name is asked for before the lock, in ``get``) and the
    # state read again: two approvals at once close the task once, the second one is a 409. The
    # completion event below still makes calls (the user-service for the contact) inside this
    # transaction: they belong to the event's own actions and cannot be moved out of it.
    locked = await repo.get(task_id, lock=True)
    if locked is None or locked.status not in OPEN_STATUSES:
        raise ApiError(
            409, "task_not_open", f"The task is already {locked.status if locked else 'gone'}"
        )
    await repo.complete(
        task_id, str(chosen["status"]) if chosen else OUTCOME_APPROVED, approver, body.note
    )

    event: EventAccepted | None = None
    if event_type:
        factory: ActionFactory = request.app.state.action_factory
        definition = await IntakeRepository(session).definition(event_type)
        # a status only for an event type that takes one (the launch event takes none)
        takes_status = bool(definition and definition.statuses)
        status = task.completion_event_status or (OUTCOME_APPROVED if takes_status else None)
        if chosen is not None and task.answers:
            status = chosen.get("event_status")
        identifiers = dict(body.identifiers)
        values = dict(body.values)
        if chosen is not None:
            if not task.answers:
                status = str(chosen["status"])
            identifiers = {**identifiers, **(chosen.get("identifiers") or {})}
            fixed = dict(chosen.get("values") or {})
            data_field = chosen.get("ask_data")
            if data_field and isinstance(fixed.get(data_field), dict):
                # a lookup answered by a person: the data the system returned is kept under "data"
                given = values.pop(data_field, None)
                if given is not None and not isinstance(given, dict):
                    raise ApiError(422, "data_not_object", "The data received is a JSON object")
                fixed[data_field] = {**fixed[data_field], "data": given or {}}
            values = {**values, **fixed}
        accepted = await accept_event(
            IntakeRepository(session),
            EventIn(
                event_type=event_type,
                dedupe_key=f"task:{task_id}:{chosen['status'] if chosen else OUTCOME_APPROVED}",
                subject=Subject(onboarding_id=task.onboarding_case_uid),
                status=status,
                reason=chosen.get("reason") if chosen is not None and task.answers else None,
                data={
                    **(task.completion_event_data or {}),
                    **({"note": body.note} if chosen is not None and body.note else {}),
                    **({"owner_user_uid": str(body.owner_user_uid)} if body.owner_user_uid else {}),
                    **(
                        {"owner_role": str(chosen["owner_role"])}
                        if chosen and chosen.get("owner_role") and body.owner_user_uid
                        else {}
                    ),
                },
                actor=approver,
                identifiers=identifiers,
                values=values,
            ),
            factory,
            caller_kind="scoped_person",
        )
        event = EventAccepted(
            inbox_uid=accepted.inbox_uid,
            status="duplicate" if accepted.duplicate else "accepted",
            onboarding_case_uid=accepted.onboarding_case_uid,
            started=accepted.started,
            tenant_uid=accepted.tenant_uid,
        )
    await session.commit()  # accept_event commits its own write; this covers a task with no event
    log.info(
        "task_approved",
        task_uid=str(task_id),
        onboarding_case_uid=str(task.onboarding_case_uid),
        role=task.for_role,
        step=task.step_code,
        event_type=task.completion_event_type,
        event_inbox_uid=str(event.inbox_uid) if event else None,
    )
    done = await repo.get(task_id)
    assert done is not None
    return Approved(
        task=_out(
            done,
            await _asks(session, done.completion_event_type),
            await _asks_values(session, done.completion_event_type),
            await _options(session, done),
        ),
        event=event,
    )


class AssignIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    # the person who takes the task; null puts it back in the department team lead's queue
    assigned_user_uid: uuid.UUID | None


@router.post("/tasks/{task_id}/assign", response_model=TaskOut)
@trusted_service_for(BFF_INTERNAL)
@audited_task("update")
async def assign_task(
    task_id: uuid.UUID,
    body: AssignIn,
    session: Session,
    scope: Scope,
    person: Annotated[Actor | None, Depends(needs_any("task.reassign"))],
) -> TaskOut:
    """Assign a department task to a person, or put it back in the lead's queue.

    Only the department's team lead (``<department>.team_lead``) may do it, not the case owner and
    not another department's lead. 404: no such task, or one the caller may not see. 409: the task
    is not open. 422: not a department task, or the person is not an active internal user who holds
    the department's specialist role in the case's tenant. Nothing in the answer names a person."""
    started = time.perf_counter()
    if person is None or person.uid is None:
        raise ApiError(400, "actor_required", "A signed-in person is required")
    repo = TaskRepository(session)
    task = await repo.get(task_id, lock=True)
    viewer = await build_viewer(session, person, scope)
    if (
        task is None
        or task.owning_tenant_uid is None
        or not scope.allows(task.owning_tenant_uid)
        or not await repo.is_visible(task_id, viewer)
    ):
        if task is not None:
            log.info(
                "access_denied",
                category="security",
                outcome="denied",
                reason="task_not_visible",
                task_id=str(task_id),
            )
        raise ApiError(404, "task_not_found", "No such task")
    department = department_of(task.for_role)
    if department is None:
        raise ApiError(422, "task_not_assignable", "Only a department task can be assigned")
    if team_lead_role(department) not in viewer.roles:
        log.info(
            "access_denied",
            category="security",
            outcome="denied",
            reason="not_department_team_lead",
            task_id=str(task_id),
            department=department,
            user_id=str(person.uid),
        )
        raise AccessDenied(logged=True)
    if task.status not in OPEN_STATUSES:
        raise ApiError(409, "task_not_open", f"The task is already {task.status}")
    target = body.assigned_user_uid
    if target is not None:
        case_scope = TenantScope(everything=False, tenant_uids=frozenset({task.owning_tenant_uid}))
        if not await StaffRepository().holds(
            target, specialist_role(department), case_scope, fresh=True
        ):
            raise ApiError(
                422,
                "assignee_not_allowed",
                f"The assignee must hold {specialist_role(department)} in the case's tenant",
            )
    previous = task.for_user_uid
    await repo.assign(task_id, target, person.uid)
    await session.commit()  # the session never commits by itself (app.db.get_session)
    log.info(
        "task_assigned" if target is not None else "task_unassigned",
        task_id=str(task_id),
        onboarding_id=str(task.onboarding_case_uid),
        department=department,
        assigned_by=str(person.uid),
        assignee_id=str(target) if target is not None else None,
        previous_assignee_id=str(previous) if previous is not None else None,
        duration_ms=round((time.perf_counter() - started) * 1000),
    )
    updated = await repo.get(task_id)
    assert updated is not None
    return _out(updated)
