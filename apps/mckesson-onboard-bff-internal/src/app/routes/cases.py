"""Command Center "Case Details": one onboarding case, for the role it is opened in.

Author: Mehzabeen Malik

GET  /api/cases/{id}?role=                             the case as one of the caller's roles sees it
GET  /api/cases/{id}/tasks                             its tasks, all the caller's roles together
POST /api/cases/{id}/tasks/{task_id}/answer            answer a task (the engine's approve)
POST /api/cases/{id}/release-review/issues/{issue_id}  Sales: settle a difference before release
POST /api/cases/{id}/release-review/config/{key}       Sales: change a preset onboarding setting

Access (MPL-351): the shared interceptor has already verified the staff member and
`queue.view_own` (answering: one of the codes the workflow runner asks for on an
approve). A case exists for a role only if it is in one of the tabs that role may see
(`rules.visible_cases`, the same rule as the dashboard and its actions) or, for the Team Lead and
the function roles, if it has or once had a task for the role (`_through_a_task`, as the workflow
runner's visibility has it); anything else is a 404,
so a role cannot probe for other people's case ids. With no role named, the case opens in the
first of the caller's roles that may see it (a link from a notification or an email names none).
The tasks routes take no role (a `?role=` is accepted and ignored): the case opens for every role of
the caller that may see it and its tasks are those of all of them together.
What the role then sees of the case is decided in `app.cases.detail` and of its tasks in
`app.cases.tasks`.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, replace

from app.cases import CaseNotFoundError
from app.cases.detail import build_case_detail, read_only, release_review
from app.cases.records import CaseRecord, StaffRecord, TaskRecord
from app.cases.rules import ROLE_FUNCTION, visible_cases
from app.cases.source import CaseActionRefusedError, CaseSource
from app.cases.tasks import (
    ANSWER_PERMISSIONS,
    build_case_tasks,
    can_answer,
    is_open,
    may_give,
    open_task_count,
    release_withheld,
    to_case_task,
    visible_to,
)
from app.deps import Staff, StaffContext
from app.routes.queue import (
    RELEASE,
    VIEW_QUEUE,
    RoleParam,
    Source,
    _me,
    _ms,
    cases_for,
    queue_role,
    queue_roles,
    staff_in_scope,
)
from authz_core import requires, requires_any
from fastapi import APIRouter, HTTPException
from mckesson_logging import get_logger
from shared_api import (
    AnswerTaskRequest,
    CaseDetailResponse,
    CaseReleaseReview,
    CaseTask,
    CaseTasksResponse,
    ChangeReleaseConfigRequest,
    ReleaseIssueAction,
    ReleaseValueSource,
    SettleReleaseIssueRequest,
    StaffRole,
)

log = get_logger(__name__)

router = APIRouter(prefix="/api", tags=["cases"])

# Refusals that mean "this changed since you loaded it" (409); the engine's refusals of the answer
# itself are 422s.
_CONFLICTS = frozenset(
    {
        "task_not_open",
        "not_live",
        "not_ready_for_review",
        "review_not_open",
        "already_settled",
    }
)
# Refusals that are not about the state: who may (403) and what the source cannot do yet (501).
_FORBIDDEN = frozenset({"not_your_case"})
_UNSUPPORTED = frozenset({"not_supported"})


def _refusal_status(reason: str) -> int:
    """One mapping for every action route: a changed state is 409, a refusal of who is 403, a
    source that cannot do it (the database source has no review editing yet) is 501, and the
    engine's refusals of the answer itself are 422."""
    if reason in _CONFLICTS:
        return 409
    if reason in _FORBIDDEN:
        return 403
    if reason in _UNSUPPORTED:
        return 501
    return 422


# A path value is logged only once the source has matched it (a case, a task, an issue, a
# setting): one that matched nothing is the caller's text, which may be anything.


@dataclass(frozen=True)
class _Opened:
    role: StaffRole
    me: StaffRecord
    case: CaseRecord
    cases: list[CaseRecord]
    # Opened through a task of the role, not through one of its dashboard tabs.
    by_task: bool = False
    # Every one of the caller's roles that may see the case (`all_roles` and `union` fill it more
    # than `role`): the tasks of the case are the union of what each of them sees.
    roles: tuple[StaffRole, ...] = ()


async def _open_case(
    case_id: str,
    staff: StaffContext,
    source: CaseSource,
    role: StaffRole | None,
    *,
    op: str,
    all_roles: bool = False,
    union: bool = False,
) -> _Opened:
    """The case, in the first of the caller's roles (or the one named) that may see it. 403 for a
    role the caller does not hold, 404 for a case none of them may see. With `all_roles` the role
    named is not used: the case opens for the caller's roles together (`_Opened.roles`). With
    `union` the page is still the named role's (or the first that sees the case), and `roles`
    lists every role of the caller that sees it, found in the same pass."""
    started = time.perf_counter()
    # Every route here returns what the case page shows, so each needs the page's own permission
    # as well as the one it declares (an action's code alone does not open a case).
    if VIEW_QUEUE not in staff.permissions:
        log.warning(
            "case_detail_refused",
            user_id=str(staff.user_uid),
            op=op,
            reason="no_view_permission",
        )
        raise HTTPException(status_code=403, detail="not_allowed")
    # A named role must be one the caller holds (403 otherwise); with none named, each of their
    # queue roles is tried in order.
    named = queue_role(staff, role) if role and not all_roles else None
    roles = queue_roles(staff) if named is None or union else [named]
    if not roles:
        queue_role(staff, None)  # raises 403 no_queue_role
    if named is not None and union:
        roles = [named, *(r for r in roles if r != named)]  # the named role's page comes first
    collect = all_roles or union
    cases_by_role = await cases_for(staff, source, roles)
    no_record: HTTPException | None = None
    named_no_record: HTTPException | None = None
    opened: _Opened | None = None
    for candidate in roles:
        cases = cases_by_role[candidate]
        try:
            me = await _me(source, candidate, staff)
        except HTTPException as exc:
            no_record = exc  # no staff record in this role: try the next one
            if candidate == named:
                named_no_record = exc
            continue
        case = visible_cases(candidate, cases, me, staff.permissions).get(case_id)
        by_task = case is None
        if case is None:
            case = await _through_a_task(source, candidate, cases, case_id)
        if case is not None:
            if opened is None:
                opened = _Opened(
                    role=candidate,
                    me=me,
                    case=case,
                    cases=cases,
                    by_task=by_task,
                    roles=(candidate,),
                )
            else:
                opened = replace(opened, roles=(*opened.roles, candidate))
            if not collect:
                return opened
    # With a named role the case must be that role's own to open.
    if opened is not None and (named is None or opened.role == named):
        return opened
    failed = named_no_record or (no_record if len(roles) == 1 else None)
    if failed is not None:
        raise failed
    log.warning(
        "case_detail_refused",
        user_id=str(staff.user_uid),
        role=role.value if role else None,
        op=op,
        reason="not_found",
        duration_ms=_ms(started),
    )
    raise HTTPException(status_code=404, detail="Case not found")


# The roles that also reach a case through a task, as the workflow runner lets them
# (`app/visibility.py` there): the Onboarding Team Lead, and the function roles (the runner's
# departments), who may open a case that has, or once had, a task for them. An Onboarding
# Specialist sees the cases they own and Sales their own cases: neither is widened.
TASK_ACCESS_ROLES = frozenset({StaffRole.onboarding_team_lead, *ROLE_FUNCTION})


async def _through_a_task(
    source: CaseSource, role: StaffRole, cases: list[CaseRecord], case_id: str
) -> CaseRecord | None:
    """A case that is in none of the role's dashboard tabs but has, or once had, a task for the
    role: the Team Lead's failed lookup on a case before its release, MDM's shell account on a
    case not yet handed to MDM. `cases` is already the caller's tenant scope, so a case of
    another tenant is not found here either."""
    if role not in TASK_ACCESS_ROLES:
        return None
    case = next((c for c in cases if c.id == case_id), None)
    if case is None:
        return None
    try:
        tasks = await _tasks(source, case.id)
    except CaseNotFoundError:
        return None
    return case if any(t.role == role.value for t in tasks) else None


async def _tasks(source: CaseSource, case_id: str) -> list[TaskRecord]:
    started = time.perf_counter()
    tasks = list(await source.tasks(case_id))
    log.debug("case_source_called", op="tasks", source=source.name, duration_ms=_ms(started))
    return tasks


async def _detail(
    opened: _Opened,
    case: CaseRecord,
    staff: StaffContext,
    source: CaseSource,
) -> CaseDetailResponse:
    """The case page for `opened.role`. `case`: the case as it stands now (after an action)."""
    try:
        extras = await source.case_extras(case.id)
        tasks = await _tasks(source, case.id)
    except CaseNotFoundError:
        raise HTTPException(status_code=404, detail="Case not found") from None
    return build_case_detail(
        role=opened.role,
        me=opened.me,
        staff=staff_in_scope(staff, await source.staff()),
        case=case,
        extras=extras,
        last_synced_at=await source.last_synced_at(),
        permissions=staff.permissions,
        # the Tasks tab lists the tasks of all the caller's roles, so its badge counts the same
        open_tasks=open_task_count(tasks, opened.roles),
        # A case the role has only through a task: while that task is open it is the role's
        # next step, as on the dashboard.
        task_next=opened.by_task and any(is_open(t) and t.role == opened.role.value for t in tasks),
        release_open=not release_withheld(tasks),
    )


@router.get("/cases/{case_id}", response_model=CaseDetailResponse)
@requires(VIEW_QUEUE)
async def case_detail(
    case_id: str, staff: Staff, source: Source, role: RoleParam = None
) -> CaseDetailResponse:
    started = time.perf_counter()
    opened = await _open_case(case_id, staff, source, role, op="detail", union=True)
    case = opened.case
    detail = await _detail(opened, case, staff, source)
    log.info(
        "case_detail_viewed",
        user_id=str(staff.user_uid),
        role=opened.role.value,
        staff_id=opened.me.id,
        case_id=case.id,
        status=case.status.value,
        read_only=detail.read_only,
        source=source.name,
        duration_ms=_ms(started),
    )
    return detail


@router.get("/cases/{case_id}/tasks", response_model=CaseTasksResponse)
@requires(VIEW_QUEUE)
async def case_tasks(
    case_id: str, staff: Staff, source: Source, role: RoleParam = None
) -> CaseTasksResponse:
    """The case's tasks for the caller's roles together. `role` is accepted and ignored."""
    started = time.perf_counter()
    opened = await _open_case(case_id, staff, source, None, op="tasks", all_roles=True)
    try:
        tasks = await _tasks(source, opened.case.id)
    except CaseNotFoundError:
        raise HTTPException(status_code=404, detail="Case not found") from None
    out = build_case_tasks(
        roles=opened.roles,
        case=opened.case,
        tasks=tasks,
        staff=staff_in_scope(staff, await source.staff()),
        cases=opened.cases,
        locked=_locked(opened),
        permissions=staff.permissions,
        assigner=staff.scope,
    )
    log.info(
        "case_tasks_viewed",
        user_id=str(staff.user_uid),
        role=opened.role.value,
        case_id=opened.case.id,
        open_tasks=len(out.open),
        source=source.name,
        duration_ms=_ms(started),
    )
    return out


async def _task_for(
    opened: _Opened, source: CaseSource, task_id: str, staff: StaffContext, op: str
) -> TaskRecord:
    """The task, if the role sees it on this case (404 otherwise, as for a case)."""
    try:
        tasks = visible_to(await _tasks(source, opened.case.id), opened.roles)
    except CaseNotFoundError:
        tasks = []
    task = next((t for t in tasks if t.id == task_id), None)
    if task is None:
        log.warning(
            "case_task_refused",
            user_id=str(staff.user_uid),
            case_id=opened.case.id,
            op=op,
            reason="not_found",
        )
        raise HTTPException(status_code=404, detail="Task not found")
    return task


def _task_refused(
    staff: StaffContext, opened: _Opened, task_id: str, op: str, reason: str, status: int = 409
) -> HTTPException:
    log.warning(
        "case_task_refused",
        user_id=str(staff.user_uid),
        role=opened.role.value,
        case_id=opened.case.id,
        task_id=task_id,
        op=op,
        reason=reason,
    )
    return HTTPException(status_code=status, detail=reason)


def _locked(opened: _Opened) -> bool:
    """Nothing on the tasks can be changed: the case is read-only in every role the caller holds
    that sees it (a role that may edit is enough to edit)."""
    return all(read_only(opened.case, r, opened.me) for r in opened.roles)


def _view(opened: _Opened, task: TaskRecord, staff: StaffContext) -> CaseTask:
    return to_case_task(
        task,
        roles=opened.roles,
        locked=_locked(opened),
        permissions=staff.permissions,
    )


@router.post("/cases/{case_id}/tasks/{task_id}/answer", response_model=CaseTask)
@requires_any(*ANSWER_PERMISSIONS)
async def answer_task(
    case_id: str,
    task_id: str,
    body: AnswerTaskRequest,
    staff: Staff,
    source: Source,
    role: RoleParam = None,
) -> CaseTask:
    """Answer a task of the caller's roles together. `role` is accepted and ignored."""
    op = "answer"
    opened = await _open_case(case_id, staff, source, None, op=op, all_roles=True)
    task = await _task_for(opened, source, task_id, staff, op)
    # A task someone already answered is a conflict (reload), not a denial.
    if not is_open(task):
        raise _task_refused(staff, opened, task.id, op, "task_not_open")
    locked = _locked(opened)
    if not can_answer(task, opened.roles, locked=locked, permissions=staff.permissions):
        raise _task_refused(staff, opened, task.id, op, "not_allowed", status=403)
    chosen = next((a for a in task.answers if a.status == body.answer), None)
    if chosen is not None and not may_give(chosen, staff.permissions):
        raise _task_refused(staff, opened, task.id, op, "not_allowed", status=403)
    started = time.perf_counter()
    try:
        done = await source.answer_task(
            opened.case.id,
            task.id,
            answer=body.answer,
            actor_id=opened.me.id,
            note=body.note,
            values=body.values,
            owner_id=body.owner_id,
        )
    except CaseNotFoundError:
        raise HTTPException(status_code=404, detail="Task not found") from None
    except CaseActionRefusedError as exc:
        # The engine's own refusals of an answer are 422s; a changed state is a 409.
        status = _refusal_status(exc.reason)
        raise _task_refused(staff, opened, task.id, op, exc.reason, status=status) from None
    log.info(
        "case_task_answered",
        user_id=str(staff.user_uid),
        role=opened.role.value,
        staff_id=opened.me.id,
        case_id=opened.case.id,
        task_id=task.id,
        step=task.step,
        answer=body.answer,
        workflow_event=chosen.event if chosen else None,
        owner_id=body.owner_id if chosen and chosen.ask_owner else None,
        source=source.name,
        duration_ms=_ms(started),
    )
    return _view(opened, done, staff)


# ── Sales' review before the release ──────────────────────────────────────────────────────────

SALES = StaffRole.bd_sales_ae


async def _reviewing(
    case_id: str, staff: StaffContext, source: CaseSource, op: str
) -> tuple[_Opened, CaseReleaseReview]:
    """The case, opened by its sales rep while it waits for its release, and its review. 404 for
    a case Sales cannot see, 409 once it is released."""
    opened = await _open_case(case_id, staff, source, SALES, op=op)
    review = await _review_of(opened, staff, source, opened.case)
    if review is None or not review.can_edit:
        log.warning(
            "case_release_review_refused",
            user_id=str(staff.user_uid),
            case_id=opened.case.id,
            op=op,
            reason="not_ready_for_review",
        )
        raise HTTPException(status_code=409, detail="not_ready_for_review")
    return opened, review


async def _review_of(
    opened: _Opened, staff: StaffContext, source: CaseSource, case: CaseRecord
) -> CaseReleaseReview | None:
    try:
        extras = await source.case_extras(case.id)
    except CaseNotFoundError:
        raise HTTPException(status_code=404, detail="Case not found") from None
    return release_review(case, extras, opened.role, opened.me, staff.permissions)


def _review_refused(staff: StaffContext, case_id: str, op: str, exc: Exception) -> HTTPException:
    if isinstance(exc, CaseActionRefusedError):
        reason = exc.reason
        status = _refusal_status(reason)
    else:
        reason, status = "not_found", 404
    log.warning(
        "case_release_review_refused",
        user_id=str(staff.user_uid),
        case_id=case_id,
        op=op,
        reason=reason,
    )
    return HTTPException(status_code=status, detail="Not found" if status == 404 else reason)


@router.post("/cases/{case_id}/release-review/issues/{issue_id}", response_model=CaseReleaseReview)
@requires(VIEW_QUEUE, RELEASE)
async def settle_release_issue(
    case_id: str,
    issue_id: str,
    body: SettleReleaseIssueRequest,
    staff: Staff,
    source: Source,
) -> CaseReleaseReview:
    op = "settle_issue"
    opened, _ = await _reviewing(case_id, staff, source, op)
    override = body.action is ReleaseIssueAction.override
    # An override keeps the opportunity's value and says why; a resolve says which value to use.
    if override and not (body.note and body.note.strip()):
        raise _review_refused(staff, opened.case.id, op, CaseActionRefusedError("reason_required"))
    if not override and body.use is None:
        raise _review_refused(staff, opened.case.id, op, CaseActionRefusedError("value_required"))
    started = time.perf_counter()
    try:
        after = await source.settle_release_issue(
            opened.case.id,
            issue_id,
            actor_id=opened.me.id,
            override=override,
            use_external=body.use is ReleaseValueSource.external,
            note=body.note,
        )
    except (CaseNotFoundError, CaseActionRefusedError) as exc:
        raise _review_refused(staff, opened.case.id, op, exc) from None
    # Which difference and how it was settled; never the values or the note.
    log.info(
        "case_release_issue_settled",
        user_id=str(staff.user_uid),
        staff_id=opened.me.id,
        case_id=opened.case.id,
        issue_id=issue_id,
        action=body.action.value,
        use=body.use.value if body.use and not override else None,
        open_issues=after.release_issues,
        source=source.name,
        duration_ms=_ms(started),
    )
    review = await _review_of(opened, staff, source, after)
    if review is None:
        raise HTTPException(status_code=409, detail="not_ready_for_review")
    return review


@router.post("/cases/{case_id}/release-review/config/{key}", response_model=CaseReleaseReview)
@requires(VIEW_QUEUE, RELEASE)
async def change_release_config(
    case_id: str,
    key: str,
    body: ChangeReleaseConfigRequest,
    staff: Staff,
    source: Source,
) -> CaseReleaseReview:
    op = "change_config"
    opened, _ = await _reviewing(case_id, staff, source, op)
    if not body.reason.strip():
        raise _review_refused(staff, opened.case.id, op, CaseActionRefusedError("reason_required"))
    started = time.perf_counter()
    try:
        after = await source.change_release_config(
            opened.case.id, key, actor_id=opened.me.id, value=body.value, reason=body.reason
        )
    except (CaseNotFoundError, CaseActionRefusedError) as exc:
        raise _review_refused(staff, opened.case.id, op, exc) from None
    log.info(
        "case_release_config_changed",
        user_id=str(staff.user_uid),
        staff_id=opened.me.id,
        case_id=opened.case.id,
        setting=key,
        source=source.name,
        duration_ms=_ms(started),
    )
    review = await _review_of(opened, staff, source, after)
    if review is None:
        raise HTTPException(status_code=409, detail="not_ready_for_review")
    return review
