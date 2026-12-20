"""Onboarding cases as the case system holds them, before any role shapes them for a queue.

These are the BFF's own records: a `CaseSource` (the mock today; the case/workflow service and
Salesforce later) fills them, and `app.cases.rules` turns them into each role's queue. Nothing
here is sent to the browser as is.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import date
from enum import StrEnum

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

    def assignable_in(self, tenant_uid: uuid.UUID) -> bool:
        """Whether a case owned by `tenant_uid` may be assigned to this person."""
        return tenant_uid in (self.assignable_tenant_uids or {self.tenant_uid})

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
