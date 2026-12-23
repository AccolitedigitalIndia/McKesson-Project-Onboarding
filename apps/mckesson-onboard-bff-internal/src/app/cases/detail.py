"""Case Details: one case as the role it is opened in sees it.

Author: Mehzabeen Malik

Pure functions over a `CaseRecord` and its `CaseExtras`, like `app.cases.rules`, so they work the
same whichever `CaseSource` supplied the case. They follow the Case Details prototype
("mckesson-case-details.html"): what needs attention, progress by function coloured for the
viewer, handoff milestones, the customer's people, dates and recent activity.

A role gets only its own parts. What it does not get is left out of the response (an empty list
or null), so nothing is sent to the browser and hidden there:

| Part              | Specialist / Team Lead | Sales | Credit / GPO / MDM |
| ----------------- | ---------------------- | ----- | ------------------ |
| Needs attention   | issues, customer items | own   | own next work      |
| Handoff readiness | all three functions    | none  | their own function |
| Functions         | all three              | all   | their own          |
| Customer's people | yes                    | yes   | no                 |

Which cases a role may open at all is `rules.visible_cases` (checked by the route).
"""

from __future__ import annotations

from collections.abc import Collection, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime

from app.cases.records import (
    AccountState,
    CaseExtras,
    CaseIssue,
    CaseRecord,
    ContactAccess,
    ContactRecord,
    CreditDecision,
    Enrollment,
    Handoff,
    InvitationState,
    IssueKind,
    MdmWork,
    ReleaseFieldRecord,
    StaffRecord,
)
from app.cases.rules import (
    ACTION_PERMISSION,
    ONBOARDING_ROLES,
    PROGRESS_FUNCTIONS,
    ROLE_FUNCTION,
    TEAM_LABELS,
    handoff,
    is_closed,
    is_sales_rep,
    is_stalled,
    issue_label,
    queue_context,
    to_queue_case,
)
from shared_api import (
    AttentionKind,
    CaseAction,
    CaseActivityEntry,
    CaseAttentionItem,
    CaseContact,
    CaseDates,
    CaseDetailResponse,
    CaseFunctionProgress,
    CaseHealth,
    CaseNextStep,
    CaseNotice,
    CaseNoticeTone,
    CaseOutcome,
    CaseProgressTone,
    CaseRecordLink,
    CaseReleaseReview,
    CaseStatus,
    CaseTone,
    CaseWaiting,
    CustomerAccessState,
    HandoffCard,
    HandoffStatus,
    HandoffStep,
    HandoffStepState,
    PacketStatus,
    QueueCase,
    QueueSourceStatus,
    QueueStaffMember,
    ReleaseCheck,
    ReleaseConfigItem,
    ReleaseField,
    ReleaseIssue,
    StaffRole,
    WaitingOnParty,
    WorkFunction,
)

DETAIL_FUNCTIONS = (WorkFunction.credit, WorkFunction.gpo, WorkFunction.mdm)

PROGRESS_LABELS: dict[WorkFunction, str] = {
    WorkFunction.customer: "Customer Response",
    WorkFunction.credit: "Credit & Underwriting",
    WorkFunction.mdm: "MDM & Identity",
    WorkFunction.gpo: "GPO Enrollment",
    WorkFunction.tech: "Technology",
}
FUNCTION_LABELS: dict[WorkFunction, str] = {
    WorkFunction.credit: "Credit & Underwriting",
    WorkFunction.gpo: "GPO Enrollment",
    WorkFunction.mdm: "MDM Setup",
}
HANDOFF_TITLES: dict[WorkFunction, str] = {
    WorkFunction.credit: "Credit",
    WorkFunction.gpo: "GPO enrollment",
    WorkFunction.mdm: "MDM account setup",
}

NO_ACTION = "No action needed"
# The review's field that names who the invitation goes to.
RELEASE_CONTACT_FIELD = "Primary contact"
RECENT_ACTIVITY = 3
WAITING_ON_ONBOARDING = "Waiting on Onboarding"


def _plural(n: int, one: str, many: str) -> str:
    return f"{n} {one if n == 1 else many}"


def _ago(days: int | None) -> str:
    if days is None:
        return ""
    return "today" if days <= 0 else f"{days}d ago"


# ── read-only, notices, next step, waiting on ─────────────────────────────────────────────────


def read_only(c: CaseRecord, role: StaffRole, me: StaffRecord) -> bool:
    """Nothing on the page can be changed: the case is closed, or it is another specialist's."""
    if is_closed(c):
        return True
    return role is StaffRole.onboarding_specialist and c.owner_id != me.id


def notices(c: CaseRecord, role: StaffRole, me: StaffRecord, owner: str) -> list[CaseNotice]:
    out: list[CaseNotice] = []
    declined = c.status is CaseStatus.declined or c.archived is CaseOutcome.declined
    if role is StaffRole.bd_sales_ae and declined:
        out.append(
            CaseNotice(
                tone=CaseNoticeTone.error,
                title=f"Credit declined: {c.practice}",
                body=(
                    "The customer has not been told yet. Credit detail stays in the credit system."
                ),
            )
        )
    if c.archived is CaseOutcome.completed or c.status is CaseStatus.complete:
        out.append(
            CaseNotice(
                tone=CaseNoticeTone.success,
                title="This onboarding is complete",
                body="The case is read-only. Activity and documents are kept for audit.",
            )
        )
    elif c.archived is CaseOutcome.cancelled:
        out.append(
            CaseNotice(
                tone=CaseNoticeTone.info,
                title="This onboarding was cancelled",
                body="The case is read-only. Activity and documents are kept for audit.",
            )
        )
    elif declined:
        out.append(
            CaseNotice(
                tone=CaseNoticeTone.info,
                title="This case is closed",
                body="The case is read-only. Activity and documents are kept for audit.",
            )
        )
    elif role is StaffRole.onboarding_specialist and c.owner_id != me.id:
        out.append(
            CaseNotice(
                tone=CaseNoticeTone.info,
                title=f"Read-only: assigned to {owner}" if c.owner_id else "Read-only: no owner",
                body="Ask your Team Lead if this case should be reassigned to you.",
            )
        )
    return out


def next_step(case: QueueCase, locked: bool, *, has_task: bool = False) -> CaseNextStep | None:
    """The viewer's next step, only when the next action is theirs to take. `has_task`: the step
    is a task of theirs on the Tasks page (the case's blocker is then someone else's, not said)."""
    action = case.next_action
    if locked or not action.mine or action.label == NO_ACTION:
        return None
    if has_task:
        return CaseNextStep(title=action.label, has_task=True)
    return CaseNextStep(title=action.label, text=case.blocker.text if case.blocker else None)


def waiting(c: CaseRecord, case: QueueCase) -> CaseWaiting:
    on = case.waiting_on
    items = 0
    title = on.label
    if on.party is WaitingOnParty.customer:
        items = len(c.missing_documents)
        title = f"Customer · {_plural(items, 'item', 'items')}" if items else "Customer"
    elif on.party is WaitingOnParty.nobody:
        title = "No one"
    return CaseWaiting(
        party=on.party,
        title=title,
        days=c.days_in_queue,
        items=items,
        sla_paused=c.sla_paused,
        reason=c.blocker.text if c.blocker else None,
    )


# ── needs attention ───────────────────────────────────────────────────────────────────────────


def _issue_item(n: int, issue: CaseIssue, owner: str) -> CaseAttentionItem:
    over = issue.opened_days - issue.limit_days
    detail = f"Owner {owner} · open {issue.opened_days}d of {issue.limit_days}d limit"
    if issue.overdue:
        detail += f" · {over}d over"
    return CaseAttentionItem(
        id=f"issue-{n}",
        kind=AttentionKind.overdue_issue if issue.overdue else AttentionKind.issue,
        tone=CaseTone.red if issue.overdue else CaseTone.amber,
        title=f"{issue_label(issue.kind)}: {issue.reason}",
        detail=detail,
    )


def _access_item(c: CaseRecord) -> CaseAttentionItem | None:
    def item(title: str, detail: str, *, has_task: bool = True) -> CaseAttentionItem:
        return CaseAttentionItem(
            id="customer-access",
            kind=AttentionKind.customer_access,
            tone=CaseTone.red,
            title=title,
            detail=detail,
            has_task=has_task,
        )

    if c.access.account is AccountState.provisioning_failed:
        return item(
            "Customer account could not be created",
            "No invitation was sent. Retry, or contact support if it fails again.",
        )
    if c.access.invitation is InvitationState.expired:
        return item(
            "Customer invitation expired", "The customer never signed in. Send a new invitation."
        )
    if c.access.account is AccountState.locked:
        # Steps 1 and 2 raise no task for a locked account (the failed call and the expired
        # invitation above each have one), so the page offers no "Review" for it.
        return item(
            "Customer account is locked",
            "The customer cannot sign in until re-invited.",
            has_task=False,
        )
    return None


def _onboarding_attention(c: CaseRecord, role: StaffRole, owner: str) -> list[CaseAttentionItem]:
    items: list[CaseAttentionItem] = []
    if role is StaffRole.onboarding_team_lead and c.owner_id is None:
        items.append(
            CaseAttentionItem(
                id="unassigned",
                kind=AttentionKind.unassigned,
                tone=CaseTone.red,
                title="This case has no owner",
                detail=(
                    "Its previous owner left the group."
                    if c.reassigned
                    else "Assign an Onboarding Specialist."
                ),
            )
        )
    items += [_issue_item(n, i, owner) for n, i in enumerate(c.issues) if not i.resolved]
    access = _access_item(c)
    if access:
        items.append(access)
    if c.missing_documents:
        n = len(c.missing_documents)
        items.append(
            CaseAttentionItem(
                id="missing-documents",
                kind=AttentionKind.waiting_on_customer,
                tone=CaseTone.gray,
                title=f"Waiting on customer: {_plural(n, 'document', 'documents')}",
                detail=" · ".join(c.missing_documents),
            )
        )
    return items


def _waiting_on_onboarding(detail: str) -> CaseAttentionItem:
    return CaseAttentionItem(
        id="waiting-on-onboarding",
        kind=AttentionKind.waiting_on_team,
        tone=CaseTone.gray,
        title=WAITING_ON_ONBOARDING,
        detail=detail,
    )


def _action(title: str, detail: str, tone: CaseTone = CaseTone.blue) -> CaseAttentionItem:
    return CaseAttentionItem(
        id="my-work", kind=AttentionKind.action, tone=tone, title=title, detail=detail
    )


def _credit_attention(c: CaseRecord) -> list[CaseAttentionItem]:
    if c.status is CaseStatus.credit_info_requested:
        return [_waiting_on_onboarding("You asked for more information before deciding.")]
    if c.credit.decision is CreditDecision.in_review:
        return [_action("Ready for your credit decision", "Package complete and validated.")]
    return []


def _gpo_attention(c: CaseRecord) -> list[CaseAttentionItem]:
    if c.gpo.done:
        return []
    if c.status is CaseStatus.returned or c.gpo.enrollment is Enrollment.rfi:
        return [_waiting_on_onboarding("You returned a form with notes or questions.")]
    if c.gpo.enrollment is Enrollment.submitted:
        back = sum(
            1 for _, s in c.gpo.packets if s in (PacketStatus.received, PacketStatus.completed)
        )
        return [
            _action(
                "Track manufacturer packets",
                f"{back} of {len(c.gpo.packets)} manufacturer responses received.",
            )
        ]
    return [
        _action("Ready to submit", "Validate the signed forms, then submit enrollment to the GPO.")
    ]


def _mdm_attention(c: CaseRecord) -> list[CaseAttentionItem]:
    state = handoff(c)
    if state is Handoff.in_progress:
        return [
            _action(
                "Complete account setup",
                "Mark the account ready to release for ordering when setup is done.",
            )
        ]
    if state in (Handoff.rfi, Handoff.returned):
        return [_waiting_on_onboarding("The case comes back to you when they reply.")]
    return []


def _sales_attention(c: CaseRecord) -> list[CaseAttentionItem]:
    if c.status is CaseStatus.ready_for_review:
        if c.release_issues:
            n = c.release_issues
            return [
                _action(
                    f"{_plural(n, 'difference', 'differences')} to review",
                    "The lookups found data that differs from the opportunity. Check each one, "
                    "then start onboarding.",
                    CaseTone.amber,
                )
            ]
        return [
            _action(
                "Ready to release",
                "Start onboarding sends the invitation to the customer and moves the case to "
                "customer intake.",
            )
        ]
    if c.status is CaseStatus.declined:
        return [
            CaseAttentionItem(
                id="credit-declined",
                kind=AttentionKind.declined,
                tone=CaseTone.red,
                title="Credit declined this customer",
                detail="Let the customer know by email or phone.",
            )
        ]
    if is_stalled(c):
        return [
            _action(
                "No progress for a day",
                c.blocker.text if c.blocker else "Nudge the team that holds the case.",
                CaseTone.amber,
            )
        ]
    return []


def attention(
    c: CaseRecord,
    role: StaffRole,
    owner: str,
    mine: bool,
) -> list[CaseAttentionItem]:
    """What needs the viewer on this case. `mine`: the next action is theirs, so the first item
    is marked as the one their next step is about."""
    if c.archived is not None or c.status is CaseStatus.complete:
        return []
    if role in ONBOARDING_ROLES:
        items = _onboarding_attention(c, role, owner)
    elif role is StaffRole.credit_specialist:
        items = _credit_attention(c)
    elif role is StaffRole.gpo_specialist:
        items = _gpo_attention(c)
    elif role is StaffRole.mdm_specialist:
        items = _mdm_attention(c)
    else:
        items = _sales_attention(c)
    if mine and items:
        items[0] = items[0].model_copy(update={"next": True})
    return items


# ── progress by function, coloured for the viewer ─────────────────────────────────────────────


@dataclass(frozen=True)
class _Signal:
    """Something holding a function up: who has to act on it and how late it is."""

    function: WorkFunction
    team: WorkFunction
    level: int  # 0 ok, 1 at risk, 2 overdue
    why: str
    label: str = ""


# The function a team's blocker holds up.
_BLOCKED_FUNCTION: dict[WorkFunction, WorkFunction] = {
    WorkFunction.customer: WorkFunction.customer,
    WorkFunction.onboarding: WorkFunction.customer,
    WorkFunction.sales: WorkFunction.credit,
    WorkFunction.credit: WorkFunction.credit,
    WorkFunction.gpo: WorkFunction.gpo,
    WorkFunction.mdm: WorkFunction.mdm,
    WorkFunction.tech: WorkFunction.tech,
}
# The teams whose signals colour a role's bars. None: every team (the Team Lead).
_ROLE_TEAMS: dict[StaffRole, frozenset[WorkFunction] | None] = {
    StaffRole.onboarding_specialist: frozenset({WorkFunction.onboarding, WorkFunction.customer}),
    StaffRole.onboarding_team_lead: None,
    StaffRole.credit_specialist: frozenset({WorkFunction.credit}),
    StaffRole.gpo_specialist: frozenset({WorkFunction.gpo}),
    StaffRole.mdm_specialist: frozenset({WorkFunction.mdm}),
    StaffRole.bd_sales_ae: frozenset({WorkFunction.sales}),
}
NO_OWNER = "No owner assigned"


def _signals(c: CaseRecord) -> list[_Signal]:
    if is_closed(c):
        return []
    out: list[_Signal] = []
    for issue in c.issues:
        if issue.resolved:
            continue
        if issue.kind is IssueKind.gpo_answers_conflict:
            fn = WorkFunction.gpo
        elif issue.team is WorkFunction.credit:
            fn = WorkFunction.credit
        else:
            fn = WorkFunction.customer
        why = (
            f"Issue open {issue.opened_days}d (limit {issue.limit_days}d)"
            if issue.overdue
            else issue.reason
        )
        out.append(_Signal(fn, WorkFunction.onboarding, 2 if issue.overdue else 1, why))
    b = c.blocker
    if b and b.text != NO_OWNER:
        if b.team is WorkFunction.sales:
            level, label = 2, "Needs action"
        elif c.health is CaseHealth.overdue:
            level, label = 2, ""
        elif c.health is CaseHealth.at_risk or is_stalled(c):
            level, label = 1, ""
        else:
            level, label = 0, ""
        out.append(_Signal(_BLOCKED_FUNCTION[b.team], b.team, level, b.text, label))
    return out


def _team_name(team: WorkFunction) -> str:
    if team is WorkFunction.customer:
        return "customer"
    if team is WorkFunction.onboarding:
        return "Onboarding"
    return f"{TEAM_LABELS[team]} team"


def function_progress(c: CaseRecord, role: StaffRole) -> list[CaseFunctionProgress]:
    mine = _ROLE_TEAMS[role]
    signals = _signals(c)
    rows: list[CaseFunctionProgress] = []
    for fn in PROGRESS_FUNCTIONS:
        percent = c.stages.get(fn, 0)
        here = [s for s in signals if s.function is fn]
        own = max(
            (s for s in here if mine is None or s.team in mine),
            key=lambda s: s.level,
            default=None,
        )
        other = next((s for s in here if mine is not None and s.team not in mine), None)
        tone = CaseProgressTone.default
        note: str | None = None
        # Who has to act, for the one role that sees every team's signals.
        who = f" · {_team_name(own.team).capitalize()}" if mine is None and own else ""
        if own and own.level:
            tone = CaseProgressTone.red if own.level == 2 else CaseProgressTone.amber
            label = own.label or ("Overdue" if own.level == 2 else "At risk")
            note = f"{label} · {own.why}{who}"
        elif percent < 100 and own:
            note = f"{own.why}{who}"
        elif percent < 100 and other:
            note = f"With {_team_name(other.team)} · nothing for you to do"
        rows.append(
            CaseFunctionProgress(
                function=fn, label=PROGRESS_LABELS[fn], percent=percent, tone=tone, note=note
            )
        )
    return rows


# ── handoff readiness ─────────────────────────────────────────────────────────────────────────


@dataclass(frozen=True)
class _Milestone:
    label: str
    done: bool
    note: str = ""
    # Whether this case needs it (one that does not is shown, never counted).
    needed: bool = True
    # Credit declined: the milestone is where the road ends (met) or cannot be met (not met).
    blocked: bool = False


NOT_NEEDED = "Not needed for this case"


def _milestones(c: CaseRecord, fn: WorkFunction, mdm: MdmWork | None = None) -> list[_Milestone]:
    """The milestones of a function, in the order of the workflow release (`config.milestone`)."""
    intake = _Milestone("Customer intake complete", c.stages.get(WorkFunction.customer, 0) >= 100)
    decision = c.credit.decision
    if fn is WorkFunction.credit:
        decided = decision in (CreditDecision.approved, CreditDecision.declined)
        note = {CreditDecision.approved: "Approved", CreditDecision.declined: "Declined"}.get(
            decision, ""
        )
        return [
            intake,
            _Milestone("Credit documents received", c.credit.ready or decided, "", True),
            _Milestone("Ready for credit review", c.credit.ready or decided, "", True),
            _Milestone("Credit review in-progress", c.credit.review_started or decided, "", True),
            _Milestone(
                "Credit decision complete",
                decided,
                note,
                blocked=decision is CreditDecision.declined,
            ),
        ]
    if fn is WorkFunction.gpo:
        packets = c.gpo.packets
        back = sum(1 for _, s in packets if s in (PacketStatus.received, PacketStatus.completed))
        signed = c.gpo.ready or c.gpo.done
        declarations = signed and "Manufacturer declarations" not in c.missing_documents
        return [
            intake,
            _Milestone("GPO enrollment form signed", signed, "", True),
            _Milestone("Manufacturer declarations signed", declarations, "", True),
            _Milestone(
                "GPO enrollment complete",
                c.gpo.done or c.gpo.enrollment is Enrollment.submitted,
                "",
                True,
            ),
            _Milestone(
                "Manufacturer responses received",
                bool(packets) and back == len(packets),
                f"{back} of {len(packets)}" if packets else "",
                True,
            ),
        ]
    work = mdm or MdmWork()
    # The shell account is asked for with the release, and only for the cases that need one.
    shell = work.shell
    released = c.status is not CaseStatus.ready_for_review
    created = bool(work.sap_account) or c.mdm.done
    priced = c.mdm.ready or c.mdm.done
    return [
        intake,
        _Milestone(
            "Shell account requested", shell and released, "" if shell else NOT_NEEDED, shell
        ),
        _Milestone("Shell account created", shell and created, "" if shell else NOT_NEEDED, shell),
        _Milestone(
            "Credit complete",
            decision is CreditDecision.approved,
            "Credit declined" if decision is CreditDecision.declined else "From the Credit track",
            blocked=decision is CreditDecision.declined,
        ),
        _Milestone("Pricing complete", priced, "Approved" if priced else "", True),
        _Milestone("Ordering block removed", work.block_removed or c.mdm.done, "", True),
    ]


def handoff_card(c: CaseRecord, fn: WorkFunction, mdm: MdmWork | None = None) -> HandoffCard:
    declined = c.credit.decision is CreditDecision.declined
    milestones = _milestones(c, fn, mdm)
    steps: list[HandoffStep] = []
    current_set = False
    for m in milestones:
        if not m.needed:
            # Shown so every case reads the same, but never the next one and never counted.
            state = HandoffStepState.todo
        elif m.done:
            # A decline is a decision made, and the end of the road.
            state = HandoffStepState.blocked if m.blocked else HandoffStepState.done
        elif not current_set:
            current_set = True
            state = HandoffStepState.blocked if m.blocked else HandoffStepState.current
        else:
            state = HandoffStepState.todo
        steps.append(HandoffStep(label=m.label, state=state, note=m.note or None))
    done_count = sum(1 for m in milestones if m.done and m.needed)
    total = sum(1 for m in milestones if m.needed)
    blocked = any(s.state is HandoffStepState.blocked for s in steps)
    if fn is WorkFunction.credit and declined:
        status = HandoffStatus.declined
    elif blocked:
        status = HandoffStatus.blocked
    elif done_count == total:
        status = HandoffStatus.complete
    elif done_count:
        status = HandoffStatus.in_progress
    else:
        status = HandoffStatus.not_started
    return HandoffCard(
        function=fn,
        title=HANDOFF_TITLES[fn],
        status=status,
        done=done_count,
        total=total,
        steps=steps,
    )


# ── the customer's people ─────────────────────────────────────────────────────────────────────


def _primary_access(c: CaseRecord) -> tuple[CustomerAccessState, str]:
    a = c.access
    if c.status is CaseStatus.ready_for_review:
        return CustomerAccessState.not_invited, "sent when Sales releases the case"
    if a.invitation is InvitationState.not_sent and a.account is AccountState.not_created:
        return CustomerAccessState.not_invited, "invitation not sent yet"
    if a.account is AccountState.provisioning_failed:
        return CustomerAccessState.provisioning_failed, "no invitation sent"
    if a.account is AccountState.locked:
        seen = a.signed_in_days_ago
        detail = f"last signed in {_ago(seen)}" if seen is not None else "not signed in"
        return CustomerAccessState.locked, detail
    sent = (
        f"sent {_ago(a.invited_days_ago)}, not signed in"
        if a.invited_days_ago is not None
        else "not signed in"
    )
    if a.invitation is InvitationState.expired:
        return CustomerAccessState.invitation_expired, sent
    if a.invitation is InvitationState.sent or a.account is AccountState.not_activated:
        return CustomerAccessState.invited, sent
    seen = a.signed_in_days_ago
    return CustomerAccessState.active, f"signed in {_ago(seen)}" if seen is not None else ""


def _other_access(p: ContactRecord) -> tuple[CustomerAccessState, str]:
    if p.access is ContactAccess.active:
        seen = f"signed in {_ago(p.access_days_ago)}" if p.access_days_ago is not None else ""
        return CustomerAccessState.active, seen
    if p.access is ContactAccess.invited:
        sent = (
            f"sent {_ago(p.access_days_ago)}, not signed in"
            if p.access_days_ago is not None
            else "not signed in"
        )
        return CustomerAccessState.invited, sent
    return CustomerAccessState.signer_only, "via DocuSign, no portal account"


def _hours_ago(hours: int) -> str:
    return f"{max(1, hours)}h ago" if hours < 24 else f"{round(hours / 24)}d ago"


def contacts(c: CaseRecord, people: Sequence[ContactRecord]) -> list[CaseContact]:
    """The customer's people, the primary contact first, each with their portal access."""
    out: list[CaseContact] = []
    for n, p in enumerate(people):
        state, detail = _primary_access(c) if n == 0 else _other_access(p)
        last = None
        if p.last_action and p.last_action_hours_ago is not None:
            last = f"{p.last_action} · {_hours_ago(p.last_action_hours_ago)}"
        out.append(
            CaseContact(
                id=p.id,
                name=p.name,
                title=p.title,
                primary=n == 0,
                access=state,
                access_detail=detail or None,
                last_activity=last,
                email=p.email,
                phone=p.phone,
            )
        )
    return out


# ── the page ──────────────────────────────────────────────────────────────────────────────────


def _sla_note(c: CaseRecord) -> str:
    if is_closed(c):
        return "Closed"
    if c.sla_paused:
        return "Clock paused · waiting on customer"
    return "Clock running"


def release_review(
    c: CaseRecord,
    extras: CaseExtras,
    role: StaffRole,
    me: StaffRecord,
    permissions: Collection[str],
) -> CaseReleaseReview | None:
    """Sales' "Review & release", while the case waits for its release. The differences are
    highlighted and do not stop a release (WF v2.1): Sales decides."""
    review = extras.release
    if (
        review is None
        or role is not StaffRole.bd_sales_ae
        or c.status is not CaseStatus.ready_for_review
        or c.archived is not None
    ):
        return None
    by_label = {f.label: f for f in review.fields}
    settled = {i.field: i.settled for i in review.issues if i.settled}

    def check(f: ReleaseFieldRecord) -> ReleaseCheck:
        if f.label in settled:
            return ReleaseCheck(settled[f.label])
        return ReleaseCheck.match if f.opportunity == f.external else ReleaseCheck.differs

    issues = [
        ReleaseIssue(
            id=i.id,
            field=i.field,
            text=i.text,
            opportunity=by_label[i.field].opportunity,
            external=by_label[i.field].external,
            source=by_label[i.field].source,
            settled=ReleaseCheck(i.settled) if i.settled else None,
            note=i.note,
        )
        for i in review.issues
        if i.field in by_label
    ]
    contact = by_label.get(RELEASE_CONTACT_FIELD)
    return CaseReleaseReview(
        fields=[
            ReleaseField(
                label=f.label,
                opportunity=f.opportunity,
                external=f.external,
                source=f.source,
                check=check(f),
            )
            for f in review.fields
        ],
        issues=issues,
        config=[
            ReleaseConfigItem(key=k.key, label=k.label, value=k.value, options=list(k.options))
            for k in review.config
        ],
        open_issues=sum(1 for i in issues if i.settled is None),
        can_edit=(is_sales_rep(c, me) and ACTION_PERMISSION[CaseAction.release] in permissions),
        contact=contact.external if contact else None,
    )


def detail_functions(role: StaffRole) -> tuple[WorkFunction, ...]:
    """The functions a role sees on the page: its own, or all three."""
    own = ROLE_FUNCTION.get(role)
    return (own,) if own else DETAIL_FUNCTIONS


def build_case_detail(
    *,
    role: StaffRole,
    me: StaffRecord,
    staff: Sequence[StaffRecord],
    case: CaseRecord,
    extras: CaseExtras,
    last_synced_at: datetime | None,
    permissions: Collection[str],
    now: datetime | None = None,
    stale_after_minutes: int = 60,
    open_tasks: int | None = None,
    task_next: bool = False,
    release_open: bool = True,
) -> CaseDetailResponse:
    """`task_next`: the role has the case only through an open task of its own (it is in none
    of the role's tabs), so that task is the viewer's next step, as on the dashboard.
    `release_open`: false while a task that comes before the Sales review is open; the release
    is then not among the case's actions (the source would refuse it)."""
    now = now or datetime.now(UTC)
    ctx = queue_context(role, me, staff, permissions, task_only=[case.id] if task_next else ())
    row = to_queue_case(case, ctx)
    if not release_open:
        row = row.model_copy(
            update={"actions": [a for a in row.actions if a is not CaseAction.release]}
        )
    owner = ctx.owner_name(case)
    locked = read_only(case, role, me)
    step = next_step(row, locked, has_task=task_next)
    functions = detail_functions(role)
    activity = extras.activity
    latest = activity[0] if activity else None
    stale = (
        last_synced_at is not None
        and (now - last_synced_at).total_seconds() > stale_after_minutes * 60
    )
    return CaseDetailResponse(
        role=role,
        me=QueueStaffMember(id=me.id, name=me.name),
        generated_at=now,
        case=row,
        read_only=locked,
        notices=notices(case, role, me, owner),
        next_step=step,
        waiting=waiting(case, row),
        # A task that is the next step is its own item on the page: no other item is marked.
        attention=attention(case, role, owner, step is not None and not task_next),
        function_progress=function_progress(case, role),
        # Sales follows progress; the milestones are the working teams'.
        handoff=(
            []
            if role is StaffRole.bd_sales_ae
            else [handoff_card(case, fn, extras.mdm_work) for fn in functions]
        ),
        contacts=None if role in ROLE_FUNCTION else contacts(case, extras.contacts),
        dates=CaseDates(
            created_on=extras.created_on,
            days_with_team=case.days_in_queue,
            sla_note=_sla_note(case),
            last_updated_at=latest.at if latest else None,
            last_updated_by=latest.actor if latest else None,
        ),
        records=[CaseRecordLink(label=r.label, value=r.value, url=r.url) for r in extras.records],
        recent_activity=[
            CaseActivityEntry(id=a.id, at=a.at, actor=a.actor, text=a.text)
            for a in activity[:RECENT_ACTIVITY]
        ],
        open_tasks=open_tasks,
        release_review=release_review(case, extras, role, me, permissions),
        source=QueueSourceStatus(stale=stale, last_synced_at=last_synced_at),
    )
