"""Command Center "My Queue": the caller's work queue, the dashboard actions, notifications.

GET  /api/queue                       the queue of the role the caller works in (see the view)
GET  /api/queue?role=                 the queue for one of the caller's roles
PUT  /api/me/view                     choose the role whose dashboard the caller works in
POST /api/cases/{id}/assign           Onboarding Team Lead: assign or change the owner
POST /api/cases/{id}/release          Sales / Account Manager: "Start onboarding"
GET  /api/notifications               newest notifications over all the caller's roles
POST /api/notifications/read          mark notifications read

Access (MPL-351): the shared interceptor has already verified the staff member and the permission
each route declares, read from the portal's own tables on this call. A staff member's roles are
the role names an administrator gave them there (`StaffContext.groups`); a queue can only be
viewed by someone who holds its role, and the portal administrator has no queue. Every action is
then checked against the role rules before the case source is asked to change it. Tenancy
(ADR-0008): a caller sees and acts on the cases, incoming practices and colleagues of their own
internal tenants only (`in_scope`); a member of the super tenant sees every tenant's. The Origin
check on state-changing calls is done by the staff resolver for every non-public route.
"""

from __future__ import annotations

import time
import uuid
from collections.abc import Sequence
from typing import Annotated, Protocol, TypeVar

from app.cases import (
    CaseActionRefusedError,
    CaseNotFoundError,
    CaseSource,
    StaffNotFoundError,
    get_case_source,
    get_notification_reads,
)
from app.cases.notifications import MAX_NOTIFICATIONS, NotificationReadStore, build_notifications
from app.cases.records import CaseRecord, StaffRecord
from app.cases.rules import (
    ACTION_PERMISSION,
    ACTION_ROLE,
    REP_ROLES,
    TASK_TAB,
    allowed_actions,
    build_queue,
    visible_cases,
)
from app.deps import Staff, StaffContext, view_store
from app.view_state import ViewStore
from authz_core import requires
from fastapi import APIRouter, Depends, HTTPException, Query, Response
from mckesson_logging import get_logger
from shared_api import (
    QUEUE_STAFF_ROLES,
    AssignCaseRequest,
    CaseAction,
    CaseActionResult,
    MarkNotificationsReadRequest,
    RoleQueueResponse,
    StaffNotification,
    StaffNotificationsResponse,
    StaffRole,
    StaffViewRequest,
    StaffViewResponse,
)

log = get_logger(__name__)

router = APIRouter(prefix="/api", tags=["queue"])

Source = Annotated[CaseSource, Depends(get_case_source)]
Reads = Annotated[NotificationReadStore, Depends(get_notification_reads)]
RoleParam = Annotated[StaffRole | None, Query(description="One of the caller's roles")]


def _ms(started: float) -> int:
    return round((time.perf_counter() - started) * 1000)


# Permission codes of the matrix (mckesson_db.permission_matrix). Viewing a queue and its
# notifications needs VIEW_QUEUE; the tabs that reach beyond the caller's own cases also need a
# team or cross-team code (rules.BROAD_VIEW_PERMISSIONS); assigning an owner is a reassignment.
# "Start onboarding" has its own code (migration CCD_0002), on top of VIEW_QUEUE. MDM has no
# dashboard action: the workflow assigns MDM work to the designated person (WF v2). The role
# rules then decide which role may act, and on which case.
VIEW_QUEUE = "queue.view_own"
# One copy of each action's code: the rules own it, the routes declare it.
REASSIGN = ACTION_PERMISSION[CaseAction.assign_owner]
RELEASE = ACTION_PERMISSION[CaseAction.release]


class _Owned(Protocol):
    @property
    def tenant_uid(self) -> uuid.UUID: ...


_T = TypeVar("_T", bound=_Owned)


def in_scope(staff: StaffContext, records: Sequence[_T]) -> list[_T]:
    """The records the caller's tenants let them see (ADR-0008): those of the tenants they belong
    to, or all of them for a member of the super tenant. No tenants means nothing. Every list a
    case source returns goes through this before a rule or an action looks at it, so a case in
    another tenant does not exist for the caller (404), whatever their role."""
    scope = staff.scope
    return [r for r in records if scope.allows(r.tenant_uid)]


async def cases_for(
    staff: StaffContext,
    source: CaseSource,
    roles: Sequence[StaffRole],
    only: str | None = None,
) -> dict[StaffRole, list[CaseRecord]]:
    """The cases each of the caller's roles may work with, by role: the caller's tenants
    (`in_scope`), then the runner's visible-case set (full view, owner, a task: the one rule the
    task list and the case page use). The same set backs the queue, the notifications, the case
    page and the actions, so a case hidden from the queue is not reachable by the side doors.
    A role decided by the sales rep (`REP_ROLES`) and a source with no task rules (the mock: the
    set is `None`) keep every case of their tenants. The runner is asked at most once; `only`
    (a by-id path: the actions) asks it about that one case instead of paging the whole set."""
    scoped = in_scope(staff, await source.cases(staff.scope))
    visible = None
    if any(r not in REP_ROLES for r in roles):
        visible = await source.visible_case_ids(only)
    return {
        r: scoped if visible is None or r in REP_ROLES else [c for c in scoped if c.id in visible]
        for r in roles
    }


def staff_in_scope(staff: StaffContext, people: Sequence[StaffRecord]) -> list[StaffRecord]:
    """The staff the caller may see: a person in several tenants stays in scope if any one of them
    is the caller's (the single tenant_uid of a person is not enough, ADR-0008)."""
    scope = staff.scope
    return [p for p in people if any(scope.allows(t) for t in p.member_tenant_uids())]


def queue_roles(staff: StaffContext) -> list[StaffRole]:
    """The caller's roles that have a queue, in STAFF_ROLE_ORDER (the highest priority first). The
    role they chose to work in (``staff.view_role``) goes first, if they still hold it: the first is
    their default for every call that names no role."""
    held = [r for r in QUEUE_STAFF_ROLES if r.value in staff.groups]
    chosen = [r for r in held if r.value == staff.view_role]
    return chosen + [r for r in held if r not in chosen]


def queue_role(staff: StaffContext, requested: StaffRole | None) -> StaffRole:
    """The role whose queue the caller asked for: held by them, and not the administrator."""
    held = queue_roles(staff)
    if not held:
        log.warning("staff_queue_denied", user_id=str(staff.user_uid), reason="no_queue_role")
        raise HTTPException(status_code=403, detail="no_queue_role")
    if requested is None:
        return held[0]
    if requested not in held:
        log.warning(
            "staff_queue_denied",
            user_id=str(staff.user_uid),
            reason="role_not_permitted",
            requested=requested.value,
        )
        raise HTTPException(status_code=403, detail="role_not_permitted")
    return requested


async def _me(source: CaseSource, role: StaffRole, staff: StaffContext) -> StaffRecord:
    started = time.perf_counter()
    try:
        me = await source.identify(role=role, email=staff.email)
    except StaffNotFoundError:
        log.warning(
            "staff_record_not_found",
            user_id=str(staff.user_uid),
            role=role.value,
            source=source.name,
            duration_ms=_ms(started),
        )
        raise HTTPException(status_code=403, detail="no_staff_record") from None
    log.debug("case_source_called", op="identify", source=source.name, duration_ms=_ms(started))
    if me.email.strip().lower() != staff.email.strip().lower():
        # The source answered with a stand-in (the mock's persona for the role), not the caller's
        # own record: say who is acting as whom. Ids only, never the email.
        log.info(
            "staff_persona_used",
            user_id=str(staff.user_uid),
            role=role.value,
            staff_id=me.id,
            source=source.name,
        )
    return me


@router.get("/queue", response_model=RoleQueueResponse)
@requires(VIEW_QUEUE)
async def role_queue(staff: Staff, source: Source, role: RoleParam = None) -> RoleQueueResponse:
    role = queue_role(staff, role)
    started = time.perf_counter()
    me = await _me(source, role, staff)
    people = staff_in_scope(staff, await source.staff())
    cases = (await cases_for(staff, source, [role]))[role]
    incoming = in_scope(staff, await source.incoming())
    synced = await source.last_synced_at()
    # The Team Lead, MDM, Credit and GPO also find the cases that have an open task for them.
    task_cases = await source.task_cases(role) if role in TASK_TAB else ()
    queue = build_queue(
        role=role,
        me=me,
        staff=people,
        cases=cases,
        incoming=incoming,
        last_synced_at=synced,
        permissions=staff.permissions,
        task_cases=task_cases,
        assigner=staff.scope,
    )
    log.info(
        "staff_queue_viewed",
        user_id=str(staff.user_uid),
        role=role.value,
        staff_id=me.id,
        source=source.name,
        case_count=len(queue.cases),
        tab_count=len(queue.tabs),
        stale=queue.source.stale,
        duration_ms=_ms(started),
    )
    return queue


# ── actions ───────────────────────────────────────────────────────────────────────────────────


async def _checked_case(
    action: CaseAction, case_id: str, staff: StaffContext, source: CaseSource
) -> tuple[CaseRecord, StaffRecord]:
    """The case, if the caller holds the action's role and the rules allow it right now."""
    role = queue_role(staff, ACTION_ROLE[action])
    me = await _me(source, role, staff)
    cases = (await cases_for(staff, source, [role], only=case_id))[role]
    # Only cases of the caller's tenants, in a tab the caller may see, exist for them: anything
    # else is a 404, so a role cannot probe for other people's case ids.
    visible = visible_cases(role, cases, me, staff.permissions)
    case = visible.get(case_id)
    if case is None:
        log.warning(
            "case_action_refused",
            user_id=str(staff.user_uid),
            action=action.value,
            case_id=case_id,
            reason="not_found",
        )
        raise HTTPException(status_code=404, detail="Case not found")
    if action not in allowed_actions(case, role, me):
        log.warning(
            "case_action_refused",
            user_id=str(staff.user_uid),
            action=action.value,
            case_id=case_id,
            reason="not_allowed_now",
        )
        raise HTTPException(status_code=409, detail="not_allowed_now")
    return case, me


def _refused(
    staff: StaffContext, action: CaseAction, case_id: str, exc: Exception
) -> HTTPException:
    not_found = isinstance(exc, CaseNotFoundError)
    reason = (
        "not_found"
        if not_found
        else exc.reason
        if isinstance(exc, CaseActionRefusedError)
        else "refused"
    )
    log.warning(
        "case_action_refused",
        user_id=str(staff.user_uid),
        action=action.value,
        case_id=case_id,
        reason=reason,
    )
    if not_found:
        return HTTPException(status_code=404, detail="Case not found")
    return HTTPException(status_code=409, detail=reason)


@router.post("/cases/{case_id}/assign", response_model=CaseActionResult)
@requires(REASSIGN)
async def assign_owner(
    case_id: str, body: AssignCaseRequest, staff: Staff, source: Source
) -> CaseActionResult:
    action = CaseAction.assign_owner
    case, me = await _checked_case(action, case_id, staff, source)
    started = time.perf_counter()
    try:
        updated = await source.assign_owner(
            case.id, body.owner_id, actor_id=me.id, assigner=staff.scope
        )
    except (CaseNotFoundError, CaseActionRefusedError) as exc:
        raise _refused(staff, action, case_id, exc) from None
    log.info(
        "case_owner_assigned",
        user_id=str(staff.user_uid),
        case_id=case.id,
        owner_id=body.owner_id,
        previous_owner_id=case.owner_id,
        source=source.name,
        duration_ms=_ms(started),
    )
    return CaseActionResult(case_id=case.id, owner_id=updated.owner_id)


@router.post("/cases/{case_id}/release", response_model=CaseActionResult)
@requires(VIEW_QUEUE, RELEASE)
async def release_case(case_id: str, staff: Staff, source: Source) -> CaseActionResult:
    action = CaseAction.release
    case, me = await _checked_case(action, case_id, staff, source)
    started = time.perf_counter()
    try:
        updated = await source.release(case.id, actor_id=me.id)
    except (CaseNotFoundError, CaseActionRefusedError) as exc:
        raise _refused(staff, action, case_id, exc) from None
    log.info(
        "case_released",
        user_id=str(staff.user_uid),
        case_id=case.id,
        status_from=case.status.value,
        source=source.name,
        duration_ms=_ms(started),
    )
    return CaseActionResult(case_id=case.id, owner_id=updated.owner_id)


# ── the current view ──────────────────────────────────────────────────────────────────────────


@router.put("/me/view", response_model=StaffViewResponse)
@requires(VIEW_QUEUE)
async def choose_view(
    body: StaffViewRequest, staff: Staff, store: Annotated[ViewStore, Depends(view_store)]
) -> StaffViewResponse:
    """Work in one of the caller's roles. The server keeps the choice with the session, so no call
    after this one carries a role. A role the caller does not hold is a 403
    (``role_not_permitted``)."""
    role = queue_role(staff, body.role)
    started = time.perf_counter()
    await store.save(role.value)
    log.info(
        "staff_view_changed",
        category="business",
        outcome="success",
        user_id=str(staff.user_uid),
        role=role.value,
        duration_ms=_ms(started),
    )
    return StaffViewResponse(role=role)


# ── notifications ─────────────────────────────────────────────────────────────────────────────


@router.get("/notifications", response_model=StaffNotificationsResponse)
@requires(VIEW_QUEUE)
async def notifications(
    staff: Staff, source: Source, reads: Reads, role: RoleParam = None
) -> StaffNotificationsResponse:
    # The notifications of all the caller's roles together: the role comes from the session, never
    # from the request. A role named in the query is still checked (a role not held is a 403, as
    # before) but not used.
    if role is not None:
        queue_role(staff, role)
    roles = queue_roles(staff)
    if not roles:
        queue_role(staff, None)  # raises 403 no_queue_role
    cases_by_role = await cases_for(staff, source, roles)
    people = staff_in_scope(staff, await source.staff())
    read_ids = reads.read_ids(str(staff.user_uid))
    items: list[StaffNotification] = []
    no_record: HTTPException | None = None
    for each in roles:
        try:
            me = await _me(source, each, staff)
        except HTTPException as exc:
            no_record = exc  # no staff record in this role: the others still count
            continue
        items.extend(
            build_notifications(
                role=each,
                me=me,
                staff=people,
                cases=cases_by_role[each],
                permissions=staff.permissions,
                read_ids=read_ids,
            )
        )
    if not items and no_record is not None and len(roles) == 1:
        raise no_record
    items.sort(key=lambda n: n.created_at, reverse=True)
    items = items[:MAX_NOTIFICATIONS]
    unread = sum(1 for n in items if not n.read)
    log.info(
        "staff_notifications_viewed",
        user_id=str(staff.user_uid),
        roles=[r.value for r in roles],
        count=len(items),
        unread=unread,
    )
    return StaffNotificationsResponse(items=items, unread=unread)


@router.post("/notifications/read", status_code=204)
@requires(VIEW_QUEUE)
async def mark_notifications_read(
    body: MarkNotificationsReadRequest, staff: Staff, reads: Reads
) -> Response:
    queue_role(staff, None)  # signed in, with a queue role
    reads.mark_read(str(staff.user_uid), body.ids)
    log.info("staff_notifications_marked_read", user_id=str(staff.user_uid), count=len(body.ids))
    return Response(status_code=204)
