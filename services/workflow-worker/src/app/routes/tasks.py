"""Tasks: list them, and approve one.

``POST /tasks/{uid}/approve`` completes the task with the outcome ``approved`` and, if the task
names a completion event (``on_complete`` of its ``create_task`` action), raises that event through
the same door as every event (``accept_event``): the event type with ``status = approved``, the
onboarding as its subject, the person as its ``actor``. So approving the contact-approval task is
what ``command_center.contact.decided`` is, and the existing decision path does the rest. The task
and the event are saved together or not at all.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Query, Request
from onboard_logging import get_logger
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import get_session
from app.errors import ApiError
from app.repository.intake import IntakeRepository
from app.repository.tasks import OPEN_STATUSES, TaskRepository, TaskRow
from app.runtime.actions import ActionFactory
from app.runtime.intake import accept_event
from app.schemas import EventAccepted, EventIn, Subject

log = get_logger(__name__)
router = APIRouter(tags=["tasks"])

OUTCOME_APPROVED = "approved"
Session = Annotated[AsyncSession, Depends(get_session)]


class TaskOut(BaseModel):
    task_id: uuid.UUID
    onboarding_id: uuid.UUID
    opportunity_id: str
    step: str | None
    queue: str
    title: str
    context: dict[str, Any]
    status: str
    priority: int
    due_at: datetime | None
    completion_event_type: str | None
    asks_identifiers: list[str] = Field(default_factory=list)  # identifier types to type in
    asks_values: list[str] = Field(default_factory=list)  # data fields to type in
    outcome: str | None
    completed_by: str | None
    completed_at: datetime | None
    created_at: datetime


class ApproveIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    actor: str = Field(min_length=1, max_length=200)  # who approves, as the source names them
    note: str | None = Field(default=None, min_length=1, max_length=1000)
    # what the completion event carries, when it records identifiers (the HIN HIBCC issued)
    identifiers: dict[str, str] = Field(default_factory=dict)
    # and the values it records (the SAP account number master data entered)
    values: dict[str, Any] = Field(default_factory=dict)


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


def _out(
    t: TaskRow, asks: list[str] | None = None, asks_values: list[str] | None = None
) -> TaskOut:
    return TaskOut(
        asks_identifiers=asks or [],
        asks_values=asks_values or [],
        task_id=t.uid,
        onboarding_id=t.onboarding_case_uid,
        opportunity_id=t.opportunity_id,
        step=t.step_code,
        queue=t.queue_key,
        title=t.title,
        context=t.context,
        status=t.status,
        priority=t.priority,
        due_at=t.due_at,
        completion_event_type=t.completion_event_type,
        outcome=t.outcome,
        completed_by=t.completed_by,
        completed_at=t.completed_at,
        created_at=t.created_at,
    )


@router.get("/tasks", response_model=list[TaskOut])
async def list_tasks(
    session: Session,
    onboarding_id: Annotated[uuid.UUID | None, Query()] = None,
    status: Annotated[str | None, Query(pattern="^(open|in_progress|done|cancelled)$")] = "open",
) -> list[TaskOut]:
    """Tasks, highest priority first. ``status`` is ``open`` (open or in progress) by default."""
    return [
        _out(
            t,
            await _asks(session, t.completion_event_type),
            await _asks_values(session, t.completion_event_type),
        )
        for t in await TaskRepository(session).find(onboarding_id, status)
    ]


@router.post("/tasks/{task_id}/approve", response_model=Approved)
async def approve_task(
    task_id: uuid.UUID, body: ApproveIn, request: Request, session: Session
) -> Approved:
    """Approve a task. 404: no such task. 409: it is already done or cancelled. Anything the
    completion event is refused for (an event type that does not take ``approved``) refuses the
    approval too, and nothing is kept."""
    repo = TaskRepository(session)
    task = await repo.get(task_id, lock=True)
    if task is None:
        raise ApiError(404, "task_not_found", "No such task")
    if task.status not in OPEN_STATUSES:
        raise ApiError(409, "task_not_open", f"The task is already {task.status}")
    await repo.complete(task_id, OUTCOME_APPROVED, body.actor, body.note)

    event: EventAccepted | None = None
    if task.completion_event_type:
        factory: ActionFactory = request.app.state.action_factory
        definition = await IntakeRepository(session).definition(task.completion_event_type)
        # a status only for an event type that takes one (the launch event takes none)
        takes_status = bool(definition and definition.statuses)
        status = task.completion_event_status or (OUTCOME_APPROVED if takes_status else None)
        accepted = await accept_event(
            IntakeRepository(session),
            EventIn(
                event_type=task.completion_event_type,
                dedupe_key=f"task:{task_id}:{OUTCOME_APPROVED}",
                subject=Subject(onboarding_id=task.onboarding_case_uid),
                status=status,
                data=task.completion_event_data or {},
                actor=body.actor,
                identifiers=body.identifiers,
                values=body.values,
            ),
            factory,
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
        queue=task.queue_key,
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
        ),
        event=event,
    )
