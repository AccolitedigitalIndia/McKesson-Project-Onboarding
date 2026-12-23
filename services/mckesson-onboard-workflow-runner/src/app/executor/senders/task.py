"""``create_task``: a work item for a person to do.

The payload the controller built (``workflow_engine.actions``): who the task is for (``role`` and
``user_type``), its ``priority``, the title, the context, and ``on_complete``, the event that
approving the task raises. The task is created in the executor's
transaction, linked to its step instance (``task_ref``), and the outbox row is then marked done in
that same transaction, so there is never a task whose row is still pending, or a done row without
its task. A retry (a row claimed again after a crash) finds the task it made and does nothing.

``assign_round_robin`` (a role key) gives the task to one person: the active internal user of that
role, in the tenant that works the case, who was given a task least recently (round robin). The
task is then theirs: ``POST /tasks/{id}/approve`` refuses anyone else, except a person who may
reassign tasks (``routes/tasks.py``). If
nobody holds the role the task is addressed to ``role`` as any other, so it is never lost.

``auto_assign_owner`` (a role key) is for the task that asks a person to pick the case owner
("Assign the case"). The system picks instead: the person of that role who owns the fewest open
cases becomes the owner, through the event ``command_center.case.assigned`` (the same event, with
the same checks, as when a person answers the task), and the task is recorded as done
(``auto_assigned``). If nobody holds the role, or the owner is refused, the task is made as any
other and a person picks. A case that already has an owner needs neither.
"""

from __future__ import annotations

from typing import Any, Literal

from mckesson_db.workflow_constants import ActionType
from mckesson_logging import get_logger
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import text

from app.config_client import current as current_catalog
from app.errors import ApiError
from app.executor.base import ActionSender, PermanentFailure, SendContext
from app.repository.intake import IntakeRepository
from app.repository.staff import StaffRepository
from app.repository.tasks import TaskRepository
from app.roles import known_task_role
from app.runtime.intake import accept_event
from app.schemas import EventIn, Subject

log = get_logger(__name__)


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
    # a role key: give the task to the person of that role whose turn it is (round robin)
    assign_round_robin: str | None = None
    # a role key: the system picks the case owner from the people of that role (round robin)
    auto_assign_owner: str | None = None
    # the task clock it runs (``app/task_clocks.py``): completing the task stops that clock
    clock: str | None = None


OWNER_ASSIGNED_EVENT = "command_center.case.assigned"
OUTCOME_AUTO_ASSIGNED = "auto_assigned"


class CreateTaskSender(ActionSender):
    action_type = ActionType.CREATE_TASK
    writes_only_own_transaction = True
    payload_model = CreateTaskPayload
    payload: CreateTaskPayload

    async def send(self, ctx: SendContext) -> None:
        repo = TaskRepository(ctx.session)
        if await repo.for_outbox(ctx.item.uid) is not None:
            return  # a retry: the task is there already
        auto_owner = False
        if self.payload.auto_assign_owner:
            picked = await self._pick_owner(ctx, self.payload.auto_assign_owner)
            if picked is None:
                return  # the case has an owner already: nobody has to pick one
            auto_owner = picked
        # TODO: round robin is the first way to pick the person for a task. The rule for choosing
        # may change (skip people who are away, weigh by open work, follow the case owner, ...):
        # change it in ``StaffRepository.next_round_robin`` and keep this call the one place.
        # If nobody is found the task stays addressed to ``payload.role`` (the Team Lead for the
        # Step 2 tasks), so it is never lost.
        person = None
        if self.payload.assign_round_robin:
            person = await StaffRepository().next_round_robin(
                ctx.session, self.payload.assign_round_robin, ctx.item.onboarding_case_uid
            )
            if person is None:
                log.info(
                    "task_assignment_fell_back_to_role",
                    reason="nobody_holds_the_role",
                    pool_role=self.payload.assign_round_robin,
                    role=self.payload.role,
                    onboarding_case_uid=str(ctx.item.onboarding_case_uid),
                )
        try:
            if not known_task_role(self.payload.role):
                # a typo in a published workflow: only the full-view roles would ever see the task
                log.warning("task_role_unknown", role=self.payload.role)
            task_uid = await repo.create(
                ctx.item.onboarding_case_uid,
                self.payload.title,
                role=self.payload.role,
                user_type=self.payload.user_type,
                priority=self.payload.priority,
                answers=self.payload.answers,
                for_user_uid=person.user_uid if person else None,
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
                    await current_catalog().task_type_code(self.payload.role, self.payload.title)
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
        if auto_owner:
            # the system picked the owner: the task stays in the history, already done
            await repo.complete(
                task_uid, OUTCOME_AUTO_ASSIGNED, "system", "The owner was picked by round robin"
            )
        if person is not None:
            log.info(
                "task_assigned_round_robin",
                task_uid=str(task_uid),
                assigned_user_uid=str(person.user_uid),
                pool_role=self.payload.assign_round_robin,
                onboarding_case_uid=str(ctx.item.onboarding_case_uid),
            )

    async def _pick_owner(self, ctx: SendContext, role: str) -> bool | None:
        """Let the system pick the case owner. None: the case has an owner already (no task is
        needed). True: the system made someone the owner (the task is recorded as done). False:
        nobody could be picked, so a person has to (the task is made as any other)."""
        case = ctx.item.onboarding_case_uid
        current = (
            await ctx.session.execute(
                text("SELECT owner_user_uid FROM runtime.onboarding_case WHERE uid = :c"),
                {"c": case},
            )
        ).scalar_one_or_none()
        if current is not None:
            log.info("case_owner_already_set", onboarding_case_uid=str(case))
            return None
        person = await StaffRepository().next_owner(ctx.session, role, case)
        if person is None:
            log.info(
                "case_owner_left_to_a_person",
                reason="nobody_holds_the_role",
                pool_role=role,
                onboarding_case_uid=str(case),
            )
            return False
        try:
            # a savepoint: a refused owner leaves nothing of the event in this transaction
            async with ctx.session.begin_nested():
                await accept_event(
                    IntakeRepository(ctx.session),
                    EventIn(
                        event_type=OWNER_ASSIGNED_EVENT,
                        dedupe_key=f"owner:{ctx.item.uid}",
                        subject=Subject(onboarding_id=case),
                        data={"owner_user_uid": str(person.user_uid), "owner_role": role},
                    ),
                    ctx.services.event_actions,
                    commit=False,
                    description="The case owner was picked by round robin",
                    caller_kind="system",
                )
        except ApiError as exc:
            log.warning(
                "case_owner_left_to_a_person",
                reason=exc.code,
                pool_role=role,
                onboarding_case_uid=str(case),
            )
            return False
        log.info(
            "case_owner_assigned_round_robin",
            owner_user_uid=str(person.user_uid),
            pool_role=role,
            onboarding_case_uid=str(case),
        )
        return True
