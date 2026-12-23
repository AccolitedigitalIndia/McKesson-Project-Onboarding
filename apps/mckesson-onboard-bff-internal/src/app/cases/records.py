"""Onboarding cases as the case system holds them, before any role shapes them for a queue.

These are the BFF's own records: a `CaseSource` (the mock today; the case/workflow service and
Salesforce later) fills them, and `app.cases.rules` turns them into each role's queue. Nothing
here is sent to the browser as is.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import date, datetime
from enum import StrEnum

from mckesson_db.access import TenantScope, owner_pool_tenants
from mckesson_db.constants import PROVIDER_SOLUTIONS_TENANT_UID
from shared_api import (
    CaseHealth,
    CaseOutcome,
    CasePriority,
    CaseStatus,
    PacketStatus,
    StaffRole,
    WaitingOnParty,
    WorkFunction,
)


class IssueKind(StrEnum):
    """An open exception on a case (Case Details "Issues")."""

    data_discrepancy = "data_discrepancy"
    gpo_answers_conflict = "gpo_answers_conflict"
    returned_by_team = "returned_by_team"
    other = "other"


class InvitationState(StrEnum):
    not_sent = "not_sent"
    sent = "sent"
    accepted = "accepted"
    expired = "expired"


class AccountState(StrEnum):
    not_created = "not_created"
    not_activated = "not_activated"
    active = "active"
    locked = "locked"
    provisioning_failed = "provisioning_failed"


class CreditDecision(StrEnum):
    none = "none"  # not sent to Credit yet
    in_review = "in_review"
    approved = "approved"
    declined = "declined"


class Enrollment(StrEnum):
    not_started = "not_started"
    in_progress = "in_progress"
    submitted = "submitted"
    rfi = "rfi"  # GPO asked Onboarding for more information


class Handoff(StrEnum):
    """Where MDM's work on a case stands. The workflow gives the MDM task to the designated MDM
    person automatically (WF v2, pilot): nobody picks it up, so it starts `in_progress`."""

    in_progress = "in_progress"
    rfi = "rfi"  # MDM asked Onboarding for more information
    returned = "returned"
    complete = "complete"


@dataclass(frozen=True)
class StaffRecord:
    id: str
    name: str
    email: str  # matched to the signed-in user; never logged
    roles: tuple[StaffRole, ...]
    # The internal tenant the person works in (ADR-0008). Provider Solutions holds the staff and
    # owns the cases of phase 1, so it is the default until a source says otherwise.
    tenant_uid: uuid.UUID = PROVIDER_SOLUTIONS_TENANT_UID
    # The internal tenants the person may be given cases in (ADR-0008). A source that knows roles
    # per tenant fills it (the db source: every tenant where the person holds
    # onboarding.specialist); empty means `tenant_uid` alone.
    assignable_tenant_uids: frozenset[uuid.UUID] = frozenset()
    # Every internal tenant the person belongs to (empty: `tenant_uid` alone).
    tenant_uids: frozenset[uuid.UUID] = frozenset()

    def assignable_in(self, tenant_uid: uuid.UUID, assigner: TenantScope | None = None) -> bool:
        """Whether a case owned by `tenant_uid` may be assigned to this person by a Team Lead with
        the scope `assigner`: they must hold the role in the case's tenant, or (for a McKesson Team
        Lead) in the McKesson tenant (`mckesson_db.access.owner_pool_tenants`)."""
        held = self.assignable_tenant_uids or {self.tenant_uid}
        return not held.isdisjoint(owner_pool_tenants(tenant_uid, assigner))

    def member_tenant_uids(self) -> frozenset[uuid.UUID]:
        """Every tenant the person is in, for the queue's scope check."""
        return frozenset({self.tenant_uid}) | self.assignable_tenant_uids | self.tenant_uids


@dataclass(frozen=True)
class Blocker:
    team: WorkFunction
    text: str


@dataclass
class CaseIssue:
    kind: IssueKind
    reason: str
    opened_days: int
    limit_days: int
    # The team that raised it (Credit for "returned by Credit"), so it is not shown twice when
    # it is also the case's blocker.
    team: WorkFunction | None = None
    resolved: bool = False

    @property
    def overdue(self) -> bool:
        return not self.resolved and self.opened_days > self.limit_days


@dataclass
class CustomerAccess:
    invitation: InvitationState = InvitationState.not_sent
    account: AccountState = AccountState.not_created
    # Case Details: when the invitation went out and when the customer last signed in.
    invited_days_ago: int | None = None
    signed_in_days_ago: int | None = None


@dataclass
class CreditInfo:
    ready: bool = False
    decision: CreditDecision = CreditDecision.none
    review_started: bool = False
    decided_days_ago: int | None = None


@dataclass
class GpoInfo:
    ready: bool = False
    done: bool = False
    enrollment: Enrollment = Enrollment.not_started
    packets: list[tuple[str, PacketStatus]] = field(default_factory=list)


@dataclass
class MdmInfo:
    ready: bool = False
    done: bool = False
    handoff: Handoff | None = None
    owner_id: str | None = None


@dataclass
class CaseRecord:
    id: str
    number: str
    practice: str
    specialty: str
    priority: CasePriority
    estimated_value: float
    owner_id: str | None  # None: unassigned
    sales_rep_id: str | None  # None: the source does not know the rep
    status: CaseStatus
    health: CaseHealth
    go_live: date | None  # None: no go-live date yet
    days_in_queue: int
    # Percent complete per function: customer, credit, mdm, gpo, tech.
    stages: dict[WorkFunction, int]
    waiting_party: WaitingOnParty
    waiting_team: WorkFunction | None = None
    reassigned: bool = False  # the owner left the group; back with the Team Lead
    sla_paused: bool = False
    blocker: Blocker | None = None
    stalled_hours: int = 0  # hours since the case last moved
    issues: list[CaseIssue] = field(default_factory=list)
    missing_documents: list[str] = field(default_factory=list)
    documents_received: int = 0
    documents_total: int = 0
    data_fields: int = 0
    access: CustomerAccess = field(default_factory=CustomerAccess)
    credit: CreditInfo = field(default_factory=CreditInfo)
    gpo: GpoInfo = field(default_factory=GpoInfo)
    mdm: MdmInfo = field(default_factory=MdmInfo)
    release_issues: int = 0  # Sales: enrichment differences to review (highlighted, not blocking)
    # The workflow has an open Sales review task with a release answer (the database source: the
    # case then is `ready_for_review`). With no known rep, any Sales AE of the tenant may release.
    awaiting_sales_review: bool = False
    # The workflow has any open task for Sales (e.g. the mandatory-fields task). With no known rep,
    # that makes the case every Sales AE's of the tenant, so they can open it and answer.
    sales_task_open: bool = False
    archived: CaseOutcome | None = None
    # When the next action on the case is due (the source says; None when nothing is dated).
    next_action_due: date | None = None
    closed_on: date | None = None
    # The internal tenant that owns the case (ADR-0008): only its members, and members of the
    # super tenant, may see or change it.
    tenant_uid: uuid.UUID = PROVIDER_SOLUTIONS_TENANT_UID


@dataclass(frozen=True)
class IncomingRecord:
    id: str
    practice: str
    owner_id: str | None
    size: str
    expected_arrival: date
    sales_rep_id: str
    priority: CasePriority
    estimated_value: float
    # The internal tenant the opportunity belongs to (ADR-0008).
    tenant_uid: uuid.UUID = PROVIDER_SOLUTIONS_TENANT_UID


# ── Case Details ──────────────────────────────────────────────────────────────────────────────
# What a source knows about one case beyond its queue row. `CaseSource.case_extras` returns it;
# `app.cases.detail` decides what each role sees of it.


class ContactAccess(StrEnum):
    """Portal access of a customer contact other than the primary one (whose access is the
    case's own `CustomerAccess`)."""

    active = "active"
    invited = "invited"
    signer_only = "signer_only"


@dataclass(frozen=True)
class ContactRecord:
    id: str
    name: str  # shown on the page; never logged
    title: str | None = None
    # None: the primary contact, whose access is the case's invitation and account.
    access: ContactAccess | None = None
    # Days since they signed in (active) or were invited (invited).
    access_days_ago: int | None = None
    last_action: str | None = None
    last_action_hours_ago: int | None = None
    # How staff reach them (the rail's Email and Call buttons). Shown on the page; never logged.
    email: str | None = None
    phone: str | None = None


@dataclass(frozen=True)
class ActivityRecord:
    id: str
    at: datetime
    actor: str  # a staff member's name, a team, "System" or "Customer"
    text: str


@dataclass(frozen=True)
class SystemRecord:
    """A record in the system of record (Salesforce): its label, its number and where to open
    it. `value` None: not created yet."""

    label: str
    value: str | None = None
    url: str | None = None


@dataclass
class MdmWork:
    # A shell account (asked for ahead of intake, to unblock GPO paperwork) or the full setup.
    shell: bool = False
    sap_account: str | None = None
    block_removed: bool = False
    # Ready to release for ordering: the account is in SAP, the ordering block may still be on.
    ready_to_release: bool = False
    # The intake checks that have not passed yet.
    unmet: frozenset[str] = frozenset()


@dataclass
class ReleaseFieldRecord:
    label: str
    opportunity: str
    external: str
    source: str


@dataclass
class ReleaseIssueRecord:
    id: str
    field: str  # a `ReleaseFieldRecord.label`
    text: str
    settled: str | None = None  # "resolved" or "overridden"
    note: str | None = None


@dataclass
class ReleaseConfigRecord:
    key: str
    label: str
    value: str
    options: tuple[str, ...]
    # Why Sales changed the preset, kept with the review and shown to nobody else.
    reason: str | None = None


@dataclass
class ReleaseReview:
    """What Sales reviews before releasing a case: the opportunity beside what the lookups
    found, the differences, and the onboarding configuration the system preset. Customer data:
    shown to the case's sales rep only, never logged."""

    fields: list[ReleaseFieldRecord] = field(default_factory=list)
    issues: list[ReleaseIssueRecord] = field(default_factory=list)
    config: list[ReleaseConfigRecord] = field(default_factory=list)


@dataclass(frozen=True)
class CaseExtras:
    created_on: date
    contacts: tuple[ContactRecord, ...] = ()
    # Newest first.
    activity: tuple[ActivityRecord, ...] = ()
    records: tuple[SystemRecord, ...] = ()
    # What the MDM milestones are read from.
    mdm_work: MdmWork = field(default_factory=MdmWork)
    # None once the case is released (or for a source that has no review data).
    release: ReleaseReview | None = None


# ── Tasks ─────────────────────────────────────────────────────────────────────────────────────
# A case's tasks as the source holds them. The workflow engine (release `onboarding_v2`) keeps
# a task with a role key, a status and the answers a person may give; `app.cases.tasks` decides
# which a role sees and what it may do with them.


@dataclass(frozen=True)
class TaskAnswerDef:
    """One answer of a task: the engine's answer option (`status`, `label`, the event it raises
    and what it asks for)."""

    status: str
    label: str
    event: str | None = None
    requires_note: bool = False
    ask_values: tuple[str, ...] = ()
    ask_owner: bool = False
    # The role the new owner must hold (`ask_owner`).
    owner_role: str | None = None
    # The engine's `reason`: "terminated_by_person" ends the onboarding.
    reason: str | None = None


@dataclass(frozen=True)
class TaskRecord:
    id: str
    case_id: str
    title: str
    # The engine's role key the task is for (`bd.sales_ae`, `onboarding.team_lead`, `primary` ...).
    role: str
    # "internal" (staff) or "external" (the customer).
    user_type: str
    status: str  # TaskStatus
    created_at: datetime
    step: str  # the workflow step code, e.g. "S01"
    # The task's step code and action position, e.g. "S01-30".
    key: str
    answers: tuple[TaskAnswerDef, ...] = ()
    open_question: str | None = None
    note: str | None = None
    outcome: str | None = None  # the answer's label, once done
    completed_by: str | None = None  # a name
    completed_at: datetime | None = None
