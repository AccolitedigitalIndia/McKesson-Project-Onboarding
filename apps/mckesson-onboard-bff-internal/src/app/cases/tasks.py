"""Case Details "Tasks": which of a case's tasks a role sees, and what it may do with each.

Author: Mehzabeen Malik

Pure functions over the `TaskRecord`s a `CaseSource` returns, like `app.cases.detail`, so they work
the same whichever source supplied them (the mock today, the workflow runner later).

The tasks are those of steps 1 and 2 of the published workflow (release `onboarding_v2` version
2). They are worked exactly as the engine works them: a task is for a role (its role key), the
person picks one of its answers, and the answer's event moves the case. A task goes to its
role's queue; the engine assigns no one, so it cannot be handed off or reassigned here.

Who sees which:

| Role                   | Tasks                                                              |
| ---------------------- | ------------------------------------------------------------------ |
| Specialist / Team Lead | every team's (the customer's own tasks too, to follow them)        |
| Sales                  | their own (engine tasks for `bd.sales_ae`: review, mandatory data) |
| Credit / GPO / MDM     | their own function's                                               |

Sales has no Tasks page in the prototype; the engine gives Sales tasks of its own (step 1), so it
has one here.
"""

from __future__ import annotations

from collections.abc import Collection, Sequence

from app.cases.records import CaseRecord, StaffRecord, TaskAnswerDef, TaskRecord
from app.cases.rules import (
    ACTION_PERMISSION,
    ONBOARDING_ROLES,
    ROLE_FUNCTION,
    TEAM_LABELS,
    is_live,
)
from mckesson_db.access import TenantScope
from shared_api import (
    STAFF_ROLE_LABELS,
    CaseAction,
    CaseTask,
    CaseTaskAnswer,
    CaseTasksResponse,
    QueueStaffMember,
    StaffRole,
    TaskStatus,
    WorkFunction,
)

# Answering a task needs one of the codes the workflow runner's proxy asks for on
# `POST /workflow/tasks/{id}/approve` (`ACT_PERMISSIONS` in `app.routes.workflow`), so the page and
# the engine agree on who may act. Pending product confirmation, as there.
ANSWER_PERMISSIONS = (
    "document.review",
    "signoff.business_unit",
    "task.reassign",
    "validation.override",
)
# An answer whose event is one of the dashboard's actions also needs that action's own code, so
# the Tasks page and the dashboard agree: releasing a case is "Start onboarding" (`case.release`,
# CCD_0002), assigning its owner is "Assign owner" (`task.reassign`). The runner asks for the
# same two (`ANSWER_EVENT_PERMISSION` in its `app/permissions.py`).
EVENT_PERMISSION: dict[str, str] = {
    "command_center.case.released": ACTION_PERMISSION[CaseAction.release],
    "command_center.case.assigned": ACTION_PERMISSION[CaseAction.assign_owner],
}

# The engine's own stand-in for outside systems: never a person's task.
SIMULATED_ROLE = "simulated_systems"
_STEP_LABELS = {
    "S01": "Step 1",
    "S02": "Step 2",
}
_OPEN = frozenset({TaskStatus.open.value, TaskStatus.in_progress.value})


def is_open(t: TaskRecord) -> bool:
    return t.status in _OPEN


# The Sales review of step 1: a task for the Sales rep whose answers include the release. The mock
# engine knows it by this key; a real task is told apart by its release answer, never by a key
# (the runner reports the step's code, "S01", which the Sales review shares with the mandatory
# fields task).
REVIEW_TASK_KEY = "S01-30"
RELEASE_EVENT = "command_center.case.released"


def is_release_review(t: TaskRecord) -> bool:
    return any(a.event == RELEASE_EVENT for a in t.answers)


def release_withheld(tasks: Sequence[TaskRecord]) -> bool:
    """The case has tasks and the Sales review is not among the open ones (a mandatory field or
    a failed lookup comes first): a release would be refused, so it is not offered. A source
    that reports no tasks says nothing either way."""
    return bool(tasks) and not any(is_open(t) and is_release_review(t) for t in tasks)


def _function(t: TaskRecord) -> WorkFunction | None:
    """The function a task belongs to: it follows from the role the task is for."""
    for role, fn in ROLE_FUNCTION.items():
        if t.role == role.value:
            return fn
    return None


def visible_to(tasks: Sequence[TaskRecord], roles: Collection[StaffRole]) -> list[TaskRecord]:
    """The tasks of a person who holds all of `roles`: what any one of them sees (an onboarding
    role every team's, a function role its function's, any other role its own)."""
    shown = [t for t in tasks if t.role != SIMULATED_ROLE]
    if any(r in ONBOARDING_ROLES for r in roles):
        return shown
    functions = {ROLE_FUNCTION[r] for r in roles if r in ROLE_FUNCTION}
    held = {r.value for r in roles}
    return [t for t in shown if t.role in held or _function(t) in functions]


def visible_tasks(tasks: Sequence[TaskRecord], role: StaffRole) -> list[TaskRecord]:
    return visible_to(tasks, (role,))


def open_task_count(tasks: Sequence[TaskRecord], roles: Collection[StaffRole]) -> int:
    return sum(1 for t in visible_to(tasks, roles) if is_open(t))


def common_function(roles: Collection[StaffRole]) -> WorkFunction | None:
    """The one function all of `roles` work in, for the "tasks of this team only" label; None when
    they differ or one of them is no function role (the page then shows every team's tasks)."""
    functions = {ROLE_FUNCTION.get(r) for r in roles}
    return next(iter(functions)) if len(functions) == 1 else None


def team_label(t: TaskRecord) -> str:
    if t.user_type == "external":
        return TEAM_LABELS[WorkFunction.customer]
    try:
        return STAFF_ROLE_LABELS[StaffRole(t.role)]
    except ValueError:
        return t.role


def answers_for(t: TaskRecord, permissions: Collection[str]) -> list[TaskAnswerDef]:
    """The task's answers the caller may give: one whose event is a dashboard action also needs
    that action's code (`EVENT_PERMISSION`)."""
    return [a for a in t.answers if may_give(a, permissions)]


def may_give(a: TaskAnswerDef, permissions: Collection[str]) -> bool:
    needed = EVENT_PERMISSION.get(a.event or "")
    return needed is None or needed in permissions


def can_answer(
    t: TaskRecord,
    roles: Collection[StaffRole],
    *,
    locked: bool,
    permissions: Collection[str],
) -> bool:
    if locked or not is_open(t) or t.user_type != "internal":
        return False
    if not any(p in permissions for p in ANSWER_PERMISSIONS):
        return False
    # A task is for its role: whoever holds that role.
    return t.role in {r.value for r in roles} and bool(answers_for(t, permissions))


def to_case_task(
    t: TaskRecord,
    *,
    roles: Collection[StaffRole],
    locked: bool,
    permissions: Collection[str],
) -> CaseTask:
    open_ = is_open(t)
    answerable = can_answer(t, roles, locked=locked, permissions=permissions)
    return CaseTask(
        id=t.id,
        title=t.title,
        step=_STEP_LABELS.get(t.step),
        team=team_label(t),
        status=TaskStatus(t.status),
        open_question=t.open_question,
        note=t.note,
        answers=[
            CaseTaskAnswer(
                status=a.status,
                label=a.label,
                requires_note=a.requires_note,
                ask_values=list(a.ask_values),
                ask_owner=a.ask_owner,
                ends_case=a.reason == "terminated_by_person",
            )
            for a in (answers_for(t, permissions) if answerable else [])
        ],
        can_answer=answerable,
        outcome=None if open_ else t.outcome,
        completed_by=None if open_ else t.completed_by,
        completed_at=None if open_ else t.completed_at,
    )


def specialists(
    case: CaseRecord,
    staff: Sequence[StaffRecord],
    cases: Sequence[CaseRecord],
    assigner: TenantScope | None = None,
) -> list[QueueStaffMember]:
    """The Onboarding Specialists of the case's tenant, with how many live cases each owns."""
    load: dict[str, int] = {}
    for c in cases:
        if c.owner_id and is_live(c):
            load[c.owner_id] = load.get(c.owner_id, 0) + 1
    return [
        QueueStaffMember(id=s.id, name=s.name, open_cases=load.get(s.id, 0))
        for s in staff
        if StaffRole.onboarding_specialist in s.roles and s.assignable_in(case.tenant_uid, assigner)
    ]


def build_case_tasks(
    *,
    roles: Sequence[StaffRole],
    case: CaseRecord,
    tasks: Sequence[TaskRecord],
    staff: Sequence[StaffRecord],
    cases: Sequence[CaseRecord],
    locked: bool,
    permissions: Collection[str],
    assigner: TenantScope | None = None,
) -> CaseTasksResponse:
    role = roles[0]  # the page's own role: the first of the caller's roles that sees the case
    shown = [
        to_case_task(t, roles=roles, locked=locked, permissions=permissions)
        for t in visible_to(tasks, roles)
    ]
    open_ = [t for t in shown if t.status in (TaskStatus.open, TaskStatus.in_progress)]
    # Newest first, as a history reads.
    done = sorted(
        (t for t in shown if t not in open_),
        key=lambda t: t.completed_at.timestamp() if t.completed_at else 0,
        reverse=True,
    )
    needs_people = any(a.ask_owner for t in open_ for a in t.answers)
    return CaseTasksResponse(
        role=role,
        read_only=locked,
        function=common_function(roles),
        open=open_,
        completed=done,
        assignees=specialists(case, staff, cases, assigner) if needs_people else [],
    )
