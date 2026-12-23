"""Role rules for the Command Center: what each role's queue holds and what happens next.

Pure functions over `CaseRecord`s, so they work the same whichever `CaseSource` supplied the
cases. They follow the Command Center prototype (v5, "mckesson-case-details.html"): per-role tabs,
next action per role, function stages for Credit / GPO / MDM. The rules engine itself is TBC
with McKesson; these are the prototype's working rules.

The web app only summarises and filters what `build_queue` returns; who may act on a case
(`allowed_actions`) is decided here and checked again by the action routes.
"""

from __future__ import annotations

from collections.abc import Collection, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime

from app.cases.records import (
    AccountState,
    CaseRecord,
    CreditDecision,
    Enrollment,
    Handoff,
    IncomingRecord,
    InvitationState,
    IssueKind,
    StaffRecord,
)
from mckesson_db.access import TenantScope
from shared_api import (
    CaseAction,
    CaseBlocker,
    CaseHealth,
    CaseOutcome,
    CaseStage,
    CaseStatus,
    DataPackage,
    FunctionProgress,
    FunctionProgressState,
    IncomingPractice,
    ManufacturerPacket,
    NextAction,
    QueueCase,
    QueueSourceStatus,
    QueueStaffMember,
    QueueTab,
    QueueTabView,
    RoleQueueResponse,
    StaffRole,
    WaitingOn,
    WaitingOnParty,
    WorkFunction,
)

TEAM_LABELS: dict[WorkFunction, str] = {
    WorkFunction.customer: "Customer",
    WorkFunction.onboarding: "Onboarding",
    WorkFunction.sales: "Sales",
    WorkFunction.credit: "Credit",
    WorkFunction.gpo: "GPO",
    WorkFunction.mdm: "MDM",
    WorkFunction.tech: "Tech",
}

# Progress by function, in the order the dashboard shows it.
PROGRESS_FUNCTIONS = (
    WorkFunction.customer,
    WorkFunction.credit,
    WorkFunction.mdm,
    WorkFunction.gpo,
    WorkFunction.tech,
)

# Function stages (key -> label, help text), from the prototype's vocabularies.
CREDIT_STAGES = {
    "new": ("New", "Credit has not started the review yet."),
    "in_process": ("In process", "Credit is reviewing the package."),
    "follow_up": ("Follow-up required", "You asked Onboarding for more information."),
}
ENROLLMENT_STAGES = {
    Enrollment.not_started: (
        "Not started",
        "No enrollment has been started with the GPO for this customer.",
    ),
    Enrollment.in_progress: (
        "In progress",
        "You've started enrollment but haven't submitted it to the GPO yet.",
    ),
    Enrollment.submitted: (
        "Submitted",
        "Enrollment has been sent to the GPO and is awaiting their confirmation.",
    ),
    Enrollment.rfi: (
        "Waiting on Onboarding",
        "You asked Onboarding for more information before you can continue.",
    ),
}
HANDOFF_STAGES = {
    Handoff.in_progress: (
        "In progress",
        "The workflow assigned this to you. Create the customer record.",
    ),
    Handoff.rfi: (
        "Waiting on Onboarding",
        "You asked Onboarding for more information. The case returns to you when they reply.",
    ),
    Handoff.returned: (
        "Returned to Onboarding",
        "You sent this back because setup can't continue. Onboarding needs to fix it first.",
    ),
    Handoff.complete: ("Completed", "The customer record has been created."),
}

ROLE_TABS: dict[StaffRole, tuple[QueueTab, ...]] = {
    StaffRole.onboarding_specialist: (
        QueueTab.my_queue,
        QueueTab.all_onboarding,
        QueueTab.archived,
    ),
    StaffRole.onboarding_team_lead: (QueueTab.team_overview, QueueTab.incoming),
    StaffRole.bd_sales_ae: (QueueTab.start_onboarding, QueueTab.pending),
    StaffRole.credit_specialist: (QueueTab.credit_queue,),
    StaffRole.gpo_specialist: (QueueTab.gpo_queue,),
    StaffRole.mdm_specialist: (QueueTab.mdm_queue,),
}

# Tabs that list cases beyond the caller's own work: other owners' cases, the whole team's, or
# practices not yet assigned. The role alone does not open them: the caller must also hold one of
# these permission codes in the database (mckesson_db.permission_matrix). Every other tab is the
# caller's own queue and needs only the route's `queue.view_own`.
BROAD_TABS: frozenset[QueueTab] = frozenset(
    {QueueTab.all_onboarding, QueueTab.team_overview, QueueTab.incoming}
)
BROAD_VIEW_PERMISSIONS: frozenset[str] = frozenset({"queue.view_team", "case.view_cross_team"})


# The tab that also lists the cases a role reaches through a task (a case in none of its tabs
# that has an open task for the role): the Onboarding Team Lead's failed lookup on a case before
# its release, the MDM Specialist's shell account on a case not yet handed to MDM. The case page
# opens for them (`routes/cases.py`, `_through_a_task`); this is where they find it. Credit and
# GPO are here too: the database holds no Credit or GPO flags, so a task is how their work reaches
# their queue.
TASK_TAB: dict[StaffRole, QueueTab] = {
    StaffRole.onboarding_team_lead: QueueTab.team_overview,
    StaffRole.mdm_specialist: QueueTab.mdm_queue,
    StaffRole.credit_specialist: QueueTab.credit_queue,
    StaffRole.gpo_specialist: QueueTab.gpo_queue,
}
# Roles whose tabs are decided by who the case belongs to (the sales rep, `is_sales_rep`), not by
# an owner or a task. The runner's visible-case set (`GET /cases/visible`) knows only owner,
# task and full view, so it must not narrow these queues: a Sales AE keeps the cases they started
# after the Sales review task is answered (the Pending tab). Decision pending in
# knowledge/context/task-driven-case-queue.md (the sales rep).
REP_ROLES: frozenset[StaffRole] = frozenset({StaffRole.bd_sales_ae})
TASK_NEXT_ACTION = "Respond to a task"


def role_tabs(role: StaffRole, permissions: Collection[str]) -> tuple[QueueTab, ...]:
    """The tabs of `role` that a caller holding `permissions` may see, in the role's order."""
    broad = not BROAD_VIEW_PERMISSIONS.isdisjoint(permissions)
    return tuple(t for t in ROLE_TABS[role] if broad or t not in BROAD_TABS)


# The role that may take each dashboard action.
ACTION_ROLE: dict[CaseAction, StaffRole] = {
    CaseAction.assign_owner: StaffRole.onboarding_team_lead,
    CaseAction.release: StaffRole.bd_sales_ae,
}

# The permission code each dashboard action needs (the matrix; the action routes declare the same
# codes). An action whose code the caller does not hold is not offered.
ACTION_PERMISSION: dict[CaseAction, str] = {
    CaseAction.assign_owner: "task.reassign",
    CaseAction.release: "case.release",
}

STALLED_AFTER_HOURS = 24
DECLINES_WINDOW_DAYS = 30  # Credit's "Declines This Month"


# ── case facts ────────────────────────────────────────────────────────────────────────────────


# One copy of each, for every Case Details page and the mock source.
ONBOARDING_ROLES = frozenset({StaffRole.onboarding_specialist, StaffRole.onboarding_team_lead})
# The function each function role works in.
ROLE_FUNCTION: dict[StaffRole, WorkFunction] = {
    StaffRole.credit_specialist: WorkFunction.credit,
    StaffRole.gpo_specialist: WorkFunction.gpo,
    StaffRole.mdm_specialist: WorkFunction.mdm,
}


def is_closed(c: CaseRecord) -> bool:
    """Finished, declined, cancelled or otherwise archived: the engine cancels a closed case's
    open tasks, so none is raised, none may be answered and nothing on the case changes."""
    return c.archived is not None or c.status in (CaseStatus.complete, CaseStatus.declined)


def returned_by_credit(c: CaseRecord) -> bool:
    return c.status is CaseStatus.returned and bool(
        c.blocker and c.blocker.team is WorkFunction.credit
    )


def is_live(c: CaseRecord) -> bool:
    """Open and in onboarding (not waiting for Sales, finished or declined)."""
    return c.archived is None and c.status not in (
        CaseStatus.ready_for_review,
        CaseStatus.complete,
        CaseStatus.declined,
    )


def is_stalled(c: CaseRecord) -> bool:
    """No progress for a day while McKesson holds it (the dashboard's "Blocked")."""
    return (
        c.archived is None
        and c.status not in (CaseStatus.waiting_on_customer, CaseStatus.complete)
        and c.stalled_hours >= STALLED_AFTER_HOURS
    )


def open_issues(c: CaseRecord) -> list[str]:
    return [i.reason for i in c.issues if not i.resolved]


def has_overdue_issue(c: CaseRecord) -> bool:
    return any(i.overdue for i in c.issues)


def progress(c: CaseRecord) -> int:
    return round(sum(c.stages.get(f, 0) for f in PROGRESS_FUNCTIONS) / len(PROGRESS_FUNCTIONS))


def handoff(c: CaseRecord) -> Handoff | None:
    if c.mdm.done:
        return Handoff.complete
    return c.mdm.handoff if c.mdm.ready else None


def sla_paused(c: CaseRecord, role: StaffRole) -> bool:
    """Whether the SLA clock is stopped for the caller's role. The case's own pause (waiting on the
    customer) holds for everyone; Credit's clock also stops while Credit waits for more
    information from Onboarding (WF v2.1, "Credit's SLA clock is stopped")."""
    if c.sla_paused:
        return True
    return role is StaffRole.credit_specialist and credit_stage(c) == "follow_up"


def credit_stage(c: CaseRecord) -> str:
    if c.status is CaseStatus.credit_info_requested:
        return "follow_up"
    return "in_process" if c.credit.review_started else "new"


def _function_state(c: CaseRecord, fn: WorkFunction) -> FunctionProgressState:
    if c.stages.get(fn, 0) >= 100:
        return FunctionProgressState.ok
    if c.blocker and c.blocker.team is fn:
        stuck = is_stalled(c) or c.health is CaseHealth.overdue
        return FunctionProgressState.blocked if stuck else FunctionProgressState.at_risk
    if fn is WorkFunction.customer and c.status is CaseStatus.waiting_on_customer:
        return FunctionProgressState.at_risk
    return FunctionProgressState.ok


def _other_issues(c: CaseRecord) -> list[str]:
    """Issues besides the blocker, for the "+N" next to it."""
    blocker_team = c.blocker.team if c.blocker else None
    issues = [
        f"{issue_label(i.kind)}: {i.reason}"
        for i in c.issues
        if not i.resolved and not (i.team is not None and i.team is blocker_team)
    ]
    return issues + [f"Missing document: {d}" for d in c.missing_documents]


def issue_label(kind: IssueKind) -> str:
    return {
        IssueKind.data_discrepancy: "Data discrepancy",
        IssueKind.gpo_answers_conflict: "GPO answers conflict",
        IssueKind.returned_by_team: "Returned by a team",
        IssueKind.other: "Issue",
    }[kind]


# Onboarding has started and the case is with Onboarding, but no specialist has it yet: it sits in
# the Onboarding Team Lead's queue until they assign one.
UNASSIGNED_ONBOARDING = "Onboarding Team Lead"


def _awaits_assignment(c: CaseRecord) -> bool:
    return (
        c.owner_id is None
        and c.archived is None
        and c.waiting_team is WorkFunction.onboarding
        and c.status not in (CaseStatus.ready_for_review, CaseStatus.declined, CaseStatus.complete)
    )


def _waiting_on(c: CaseRecord) -> WaitingOn:
    if c.waiting_party is WaitingOnParty.customer:
        return WaitingOn(party=c.waiting_party, team=WorkFunction.customer, label="Customer")
    if c.waiting_party is WaitingOnParty.nobody or c.waiting_team is None:
        return WaitingOn(party=WaitingOnParty.nobody, label="Nobody")
    if _awaits_assignment(c):
        return WaitingOn(party=c.waiting_party, team=c.waiting_team, label=UNASSIGNED_ONBOARDING)
    return WaitingOn(party=c.waiting_party, team=c.waiting_team, label=TEAM_LABELS[c.waiting_team])


# ── who acts next ─────────────────────────────────────────────────────────────────────────────


@dataclass(frozen=True)
class _Ctx:
    role: StaffRole
    me: StaffRecord
    names: dict[str, str]
    permissions: frozenset[str]
    # The Onboarding Specialists the caller can see: who a case may be assigned to.
    specialists: tuple[StaffRecord, ...] = ()
    # The caller's tenant scope: it decides which of them they may pick for a case.
    assigner: TenantScope | None = None
    # The cases listed only because they have an open task for the role (`TASK_TAB`).
    task_only: frozenset[str] = frozenset()

    def owner_name(self, c: CaseRecord) -> str:
        return self.names.get(c.owner_id or "", "Unassigned")


def _issue_next(c: CaseRecord) -> str:
    issues = [i for i in c.issues if not i.resolved]
    if len(issues) > 1:
        return f"Review {len(issues)} items"
    issue = issues[0]
    if issue.kind is IssueKind.data_discrepancy:
        return "Follow up with customer"
    if issue.kind is IssueKind.gpo_answers_conflict:
        return "Reconcile answers"
    if issue.kind is IssueKind.returned_by_team:
        team = issue.team or (c.blocker.team if c.blocker else None)
        return f"Respond to {TEAM_LABELS[team]}" if team else "Respond to team"
    return "Review item"


_SPECIALIST_STATUS_NEXT = {
    CaseStatus.waiting_on_customer: "Follow up with customer",
    CaseStatus.credit_info_requested: "Send credit information",
    CaseStatus.with_credit: "Follow up with Credit",
    CaseStatus.with_gpo: "Follow up with GPO",
    CaseStatus.with_mdm: "Follow up with MDM",
}


def _specialist_next(c: CaseRecord, ctx: _Ctx) -> str:
    if c.access.account is AccountState.provisioning_failed:
        return "Retry invitation"
    if c.access.invitation is InvitationState.expired or c.access.account is AccountState.locked:
        return "Re-invite customer"
    if c.archived is not None or c.status in (CaseStatus.complete, CaseStatus.declined):
        return "No action needed"
    if open_issues(c):
        return _issue_next(c)
    if c.status in _SPECIALIST_STATUS_NEXT:
        return _SPECIALIST_STATUS_NEXT[c.status]
    if c.blocker and c.blocker.team is WorkFunction.tech:
        return "Follow up with Tech"
    if c.missing_documents:
        return "Collect missing documents"
    return "Continue onboarding"


def next_action(c: CaseRecord, ctx: _Ctx) -> NextAction:
    role, me = ctx.role, ctx.me
    you = NextAction(label="", owner_label="You", mine=True)
    # Listed for its task alone: the task is what there is to do.
    if c.id in ctx.task_only:
        return you.model_copy(update={"label": TASK_NEXT_ACTION})

    if role is StaffRole.onboarding_specialist:
        mine = c.owner_id == me.id
        return NextAction(
            label=_specialist_next(c, ctx),
            owner_label="You" if mine else ctx.owner_name(c),
            mine=mine,
        )

    if role is StaffRole.onboarding_team_lead:
        if c.reassigned and c.owner_id is None:
            return you.model_copy(update={"label": "Reassign to a specialist"})
        if c.owner_id is None:
            return you.model_copy(update={"label": "Assign an owner"})
        if has_overdue_issue(c):
            return you.model_copy(update={"label": "Escalate item"})
        if is_stalled(c):
            return you.model_copy(update={"label": "Check in with owner"})
        return NextAction(label="No action needed", owner_label=ctx.owner_name(c), mine=False)

    if role is StaffRole.credit_specialist:
        if c.status is CaseStatus.credit_info_requested:
            return NextAction(
                label="Waiting on Onboarding", owner_label=ctx.owner_name(c), mine=False
            )
        return you.model_copy(update={"label": "Review"})

    if role is StaffRole.gpo_specialist:
        if c.status is CaseStatus.returned or c.gpo.enrollment is Enrollment.rfi:
            return NextAction(
                label="Waiting on Onboarding", owner_label=ctx.owner_name(c), mine=False
            )
        if c.gpo.enrollment is Enrollment.submitted:
            return you.model_copy(update={"label": "Track manufacturer packets"})
        return you.model_copy(update={"label": "Submit enrollment"})

    if role is StaffRole.bd_sales_ae:
        if c.status is CaseStatus.ready_for_review:
            return you.model_copy(update={"label": "Validate & start onboarding"})
        if c.status is CaseStatus.declined:
            return you.model_copy(update={"label": "Review decline"})
        if is_stalled(c):
            return you.model_copy(update={"label": "Nudge"})
        waiting = _waiting_on(c)
        return NextAction(
            label=f"Waiting on {waiting.label}", owner_label=waiting.label, mine=False
        )

    if role is StaffRole.mdm_specialist:
        h = handoff(c)
        if h is Handoff.in_progress:
            mine = c.mdm.owner_id == me.id
            owner = "You" if mine else ctx.names.get(c.mdm.owner_id or "", "MDM")
            return NextAction(label="Complete setup", owner_label=owner, mine=mine)
        if h in (Handoff.rfi, Handoff.returned):
            return NextAction(
                label="Waiting on Onboarding", owner_label=ctx.owner_name(c), mine=False
            )
        return NextAction(label="No action needed", owner_label="MDM", mine=False)

    return NextAction(label="No action needed", owner_label="", mine=False)


def stage(c: CaseRecord, role: StaffRole) -> CaseStage | None:
    if role is StaffRole.credit_specialist:
        key = credit_stage(c)
        label, text = CREDIT_STAGES[key]
        return CaseStage(key=key, label=label, description=text)
    if role is StaffRole.gpo_specialist:
        e = c.gpo.enrollment
        label, text = ENROLLMENT_STAGES[e]
        return CaseStage(key=e.value, label=label, description=text)
    if role is StaffRole.mdm_specialist:
        h = handoff(c)
        if h is None:
            return None
        label, text = HANDOFF_STAGES[h]
        return CaseStage(key=h.value, label=label, description=text)
    return None


def is_sales_rep(c: CaseRecord, me: StaffRecord) -> bool:
    """`me` is the case's sales rep. A case whose rep the source does not know (the database has no
    opportunity owner yet) that waits for the Sales review, or has any other open Sales task, is
    every Sales AE's of its tenant: the caller's tenants are checked before any rule sees the case.
    """
    if c.sales_rep_id is None:
        return c.awaiting_sales_review or c.sales_task_open
    return c.sales_rep_id == me.id


def allowed_actions(c: CaseRecord, role: StaffRole, me: StaffRecord) -> list[CaseAction]:
    """Dashboard actions `me`, acting in `role`, may take on this case now."""
    if role is StaffRole.onboarding_team_lead and is_live(c):
        return [CaseAction.assign_owner]
    if (
        role is StaffRole.bd_sales_ae
        and c.status is CaseStatus.ready_for_review
        and not is_closed(c)
        and is_sales_rep(c, me)
    ):
        return [CaseAction.release]
    return []


# ── tabs ──────────────────────────────────────────────────────────────────────────────────────


def tab_cases(tab: QueueTab, cases: Sequence[CaseRecord], me: StaffRecord) -> list[CaseRecord]:
    def mine(c: CaseRecord) -> bool:
        return c.owner_id == me.id

    def rep(c: CaseRecord) -> bool:
        return is_sales_rep(c, me)

    selectors = {
        QueueTab.my_queue: lambda c: mine(c) and is_live(c),
        QueueTab.all_onboarding: is_live,
        QueueTab.archived: lambda c: (
            mine(c) and (c.archived is not None or c.status is CaseStatus.declined)
        ),
        QueueTab.team_overview: is_live,
        QueueTab.credit_queue: lambda c: (
            c.archived is None and c.credit.ready and c.credit.decision is CreditDecision.in_review
        ),
        QueueTab.gpo_queue: lambda c: (
            c.archived is None
            and c.status is not CaseStatus.declined
            and c.gpo.ready
            and not c.gpo.done
        ),
        # A case cancelled while it waited for its release is closed: there is nothing to start.
        QueueTab.start_onboarding: lambda c: (
            c.archived is None and c.status is CaseStatus.ready_for_review and rep(c)
        ),
        QueueTab.pending: lambda c: (
            c.archived is None and c.status is not CaseStatus.ready_for_review and rep(c)
        ),
        # The workflow assigns MDM work to one person automatically: the queue is theirs alone.
        QueueTab.mdm_queue: lambda c: (
            c.archived is None and c.mdm.ready and not c.mdm.done and c.mdm.owner_id == me.id
        ),
    }
    select = selectors.get(tab)
    return [c for c in cases if select(c)] if select else []


def first_tab_cases(
    role: StaffRole, cases: Sequence[CaseRecord], me: StaffRecord, permissions: Collection[str]
) -> list[CaseRecord]:
    """The cases of the first tab the caller may see (none if they may see no tab)."""
    tabs = role_tabs(role, permissions)
    return tab_cases(tabs[0], cases, me) if tabs else []


def visible_cases(
    role: StaffRole, cases: Sequence[CaseRecord], me: StaffRecord, permissions: Collection[str]
) -> dict[str, CaseRecord]:
    """Every case in a tab the caller may see, by id: the only cases that exist for them."""
    return {c.id: c for tab in role_tabs(role, permissions) for c in tab_cases(tab, cases, me)}


# ── the queue ─────────────────────────────────────────────────────────────────────────────────


def to_queue_case(c: CaseRecord, ctx: _Ctx) -> QueueCase:
    owner = (
        QueueStaffMember(id=c.owner_id, name=ctx.names.get(c.owner_id, c.owner_id))
        if c.owner_id
        else None
    )
    archived = c.archived or (CaseOutcome.declined if c.status is CaseStatus.declined else None)
    actions = [
        a for a in allowed_actions(c, ctx.role, ctx.me) if ACTION_PERMISSION[a] in ctx.permissions
    ]
    return QueueCase(
        id=c.id,
        case_number=c.number,
        practice=c.practice,
        specialty=c.specialty,
        priority=c.priority,
        estimated_value=c.estimated_value,
        owner=owner,
        owner_is_me=c.owner_id == ctx.me.id,
        reassigned=c.reassigned and c.owner_id is None,
        sales_rep=ctx.names.get(c.sales_rep_id) if c.sales_rep_id else None,
        status=c.status,
        # A case whose clock is stopped for this role only (Credit waiting on Onboarding) is not
        # late for that role: its own lateness is counted where the work now sits.
        health=(CaseHealth.on_track if sla_paused(c, ctx.role) and not c.sla_paused else c.health),
        sla_paused=sla_paused(c, ctx.role),
        go_live_date=c.go_live,
        next_action_date=c.next_action_due,
        days_in_queue=c.days_in_queue,
        progress=progress(c),
        function_progress=[
            FunctionProgress(function=f, percent=c.stages.get(f, 0), state=_function_state(c, f))
            for f in PROGRESS_FUNCTIONS
        ],
        blocker=CaseBlocker(team=c.blocker.team, text=c.blocker.text) if c.blocker else None,
        stalled=is_stalled(c),
        open_issue_count=len(open_issues(c)),
        overdue_issue=has_overdue_issue(c),
        other_issues=_other_issues(c),
        waiting_on=_waiting_on(c),
        next_action=next_action(c, ctx),
        stage=stage(c, ctx.role),
        packets=[ManufacturerPacket(manufacturer=m, status=s) for m, s in c.gpo.packets],
        release_issue_count=c.release_issues,
        data_package=(
            DataPackage(
                fields=c.data_fields,
                documents_received=c.documents_received,
                documents_total=c.documents_total,
            )
            if c.mdm.ready
            else None
        ),
        outcome=archived,
        closed_on=c.closed_on,
        actions=actions,
        # A case is assigned inside the tenant that owns it (the source enforces the same).
        assignee_ids=(
            [s.id for s in ctx.specialists if s.assignable_in(c.tenant_uid, ctx.assigner)]
            if CaseAction.assign_owner in actions
            else []
        ),
    )


def build_queue(
    *,
    role: StaffRole,
    me: StaffRecord,
    staff: Sequence[StaffRecord],
    cases: Sequence[CaseRecord],
    incoming: Sequence[IncomingRecord],
    last_synced_at: datetime | None,
    permissions: Collection[str],
    now: datetime | None = None,
    stale_after_minutes: int = 60,
    task_cases: Collection[str] = (),
    assigner: TenantScope | None = None,
) -> RoleQueueResponse:
    """`task_cases`: the ids of the cases that have an open task for the role (the source says
    which). Those in none of the role's tabs are added to the role's `TASK_TAB`."""
    now = now or datetime.now(UTC)
    tabs: list[QueueTabView] = []
    shown: dict[str, CaseRecord] = {}
    allowed = role_tabs(role, permissions)
    sees_team = not BROAD_VIEW_PERMISSIONS.isdisjoint(permissions)
    listed = {c.id for tab in allowed for c in tab_cases(tab, cases, me)}
    by_task = [
        c
        for c in cases
        if c.id in task_cases and c.id not in listed and not is_closed(c) and TASK_TAB.get(role)
    ]
    ctx = queue_context(
        role, me, staff, permissions, task_only=[c.id for c in by_task], assigner=assigner
    )
    for tab in allowed:
        if tab is QueueTab.incoming:
            tabs.append(QueueTabView(id=tab, case_ids=[i.id for i in incoming]))
            continue
        selected = tab_cases(tab, cases, me)
        if tab is TASK_TAB.get(role):
            selected = [*selected, *by_task]
        tabs.append(QueueTabView(id=tab, case_ids=[c.id for c in selected]))
        for c in selected:
            shown.setdefault(c.id, c)

    assignees: list[QueueStaffMember] = []
    if role is StaffRole.onboarding_team_lead and sees_team:
        assignees = [
            QueueStaffMember(
                id=s.id,
                name=s.name,
                open_cases=sum(1 for c in cases if c.owner_id == s.id and is_live(c)),
            )
            for s in staff
            if StaffRole.onboarding_specialist in s.roles
        ]

    stale = (
        last_synced_at is not None
        and (now - last_synced_at).total_seconds() > stale_after_minutes * 60
    )
    return RoleQueueResponse(
        role=role,
        me=QueueStaffMember(id=me.id, name=me.name),
        generated_at=now,
        tabs=tabs,
        cases=[to_queue_case(c, ctx) for c in shown.values()],
        incoming=(
            [
                IncomingPractice(
                    id=i.id,
                    practice=i.practice,
                    owner_name=ctx.names.get(i.owner_id) if i.owner_id else None,
                    size=i.size,
                    expected_arrival=i.expected_arrival,
                    sales_rep=ctx.names.get(i.sales_rep_id, i.sales_rep_id),
                    priority=i.priority,
                    estimated_value=i.estimated_value,
                )
                for i in incoming
            ]
            if QueueTab.incoming in allowed
            else []
        ),
        assignees=assignees,
        declined_recently=(
            sum(
                1
                for c in cases
                if c.credit.decision is CreditDecision.declined
                # A decline with no date is not counted as recent.
                and c.credit.decided_days_ago is not None
                and c.credit.decided_days_ago <= DECLINES_WINDOW_DAYS
            )
            if role is StaffRole.credit_specialist
            else 0
        ),
        source=QueueSourceStatus(stale=stale, last_synced_at=last_synced_at),
    )


def queue_context(
    role: StaffRole,
    me: StaffRecord,
    staff: Sequence[StaffRecord],
    permissions: Collection[str],
    task_only: Collection[str] = (),
    assigner: TenantScope | None = None,
) -> _Ctx:
    return _Ctx(
        role=role,
        me=me,
        names={s.id: s.name for s in staff},
        permissions=frozenset(permissions),
        specialists=tuple(s for s in staff if StaffRole.onboarding_specialist in s.roles),
        task_only=frozenset(task_only),
        assigner=assigner,
    )
