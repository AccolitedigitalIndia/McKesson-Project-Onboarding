"""``create_task``: a work item for a person to do.

The payload the controller built (``workflow_engine.actions``): who the task is for (``role`` and
``user_type``), its ``priority``, the title, the context, and ``on_complete``, the event that
approving the task raises. The task is created in the executor's
transaction, linked to its step instance (``task_ref``), and the outbox row is then marked done in
that same transaction, so there is never a task whose row is still pending, or a done row without
its task. A retry (a row claimed again after a crash) finds the task it made and does nothing.
"""

from __future__ import annotations

from typing import Any, Literal

from mckesson_db.workflow_constants import ActionType
from pydantic import BaseModel, ConfigDict, Field

from app.executor.base import ActionSender, PermanentFailure, SendContext
from app.repository.tasks import TaskRepository
from app.task_types import TaskTypeRepository


class OnComplete(BaseModel):
    model_config = ConfigDict(extra="forbid")

    event: str = Field(min_length=1)
    status: str | None = None  # the status the event is raised with (it may take none)
    data: dict[str, str] = Field(default_factory=dict)  # what the event carries


# The context key that holds the open question of a task (not shown as an ordinary context line).
OPEN_QUESTION_KEY = "_open_question"


class CreateTaskPayload(BaseModel):
    model_config = ConfigDict(extra="ignore")

    title: str = Field(min_length=1)
    context: dict[str, Any] = Field(default_factory=dict)
    on_complete: OnComplete | None = None
    # who the task is for, and how urgent it is (higher is more urgent)
    role: str = Field(min_length=1)
    user_type: Literal["internal", "external"]
    priority: int = Field(default=1, ge=1)
    # the choices the task is completed with (see ``workflow_engine.actions``): None, approve it
    answers: list[dict[str, Any]] | None = None
    # what is not decided about this task: shown as a red alert next to it (kept in the context)
    open_question: str | None = None
    # the task clock it runs (``app/task_clocks.py``): completing the task stops that clock
    clock: str | None = None


class CreateTaskSender(ActionSender):
    action_type = ActionType.CREATE_TASK
    writes_only_own_transaction = True
    payload_model = CreateTaskPayload
    payload: CreateTaskPayload

    async def send(self, ctx: SendContext) -> None:
        repo = TaskRepository(ctx.session)
        if await repo.for_outbox(ctx.item.uid) is not None:
            return  # a retry: the task is there already
        try:
            task_uid = await repo.create(
                ctx.item.onboarding_case_uid,
                self.payload.title,
                role=self.payload.role,
                user_type=self.payload.user_type,
                priority=self.payload.priority,
                answers=self.payload.answers,
                context={
                    **self.payload.context,
                    **(
                        {OPEN_QUESTION_KEY: self.payload.open_question}
                        if self.payload.open_question
                        else {}
                    ),
                },
                step_instance_uid=ctx.item.workflow_step_instance_uid,
                outbox_action_uid=ctx.item.uid,
                clock_name=self.payload.clock,
                task_type=(
                    await TaskTypeRepository(ctx.session).resolve(
                        self.payload.role, self.payload.title
                    )
                    if self.payload.user_type == "internal"
                    else None
                ),
                completion_event_type=self.payload.on_complete.event
                if self.payload.on_complete
                else None,
                completion_event_status=self.payload.on_complete.status
                if self.payload.on_complete
                else None,
                completion_event_data=self.payload.on_complete.data
                if self.payload.on_complete
                else None,
            )
        except LookupError:
            raise PermanentFailure("the onboarding does not exist") from None
        if ctx.item.workflow_step_instance_uid is not None:
            await repo.link_to_step(ctx.item.workflow_step_instance_uid, task_uid)
