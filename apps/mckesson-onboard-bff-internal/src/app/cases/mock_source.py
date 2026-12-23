"""LOCAL/DEV ONLY `CaseSource`: onboarding cases from `mock_cases.json`, held in memory.

Stands in for the case/workflow service and the Salesforce sync until they exist, so the
Command Center can be built and demoed against realistic data. Dates in the fixture are days
from today, so the queue never goes stale. Dashboard actions (assign, release, pick up) change
the in-memory copy only: they are lost when the API restarts. Refused outside
ENVIRONMENT=local|development|dev (see `app.cases.load_case_source`).

The signed-in user is matched to a fixture staff member by email. Anyone else (a real Okta user
on the dev deployment) acts as the role's persona, so every role has a queue to look at.
"""

from __future__ import annotations

import asyncio
import copy
import dataclasses
import json
import uuid
from collections.abc import Collection, Mapping, Sequence
from datetime import UTC, date, datetime, time, timedelta
from pathlib import Path
from typing import Any

from app.cases.mock_tasks import (
    CANCELLED,
    ENGINE_TASKS,
    LOOKUP_TASK,
    MANDATORY_MISSING,
    SHELL_CREATED,
    is_closed,
    lookup_failed_fact,
    raised_tasks,
)
from app.cases.records import (
    AccountState,
    ActivityRecord,
    Blocker,
    CaseExtras,
    CaseIssue,
    CaseRecord,
    ContactAccess,
    ContactRecord,
    CreditDecision,
    CreditInfo,
    CustomerAccess,
    Enrollment,
    GpoInfo,
    Handoff,
    IncomingRecord,
    InvitationState,
    IssueKind,
    MdmInfo,
    MdmWork,
    ReleaseConfigRecord,
    ReleaseFieldRecord,
    ReleaseIssueRecord,
    ReleaseReview,
    StaffRecord,
    SystemRecord,
    TaskAnswerDef,
    TaskRecord,
)
from app.cases.rules import is_live
from app.cases.source import CaseActionRefusedError, CaseNotFoundError, StaffNotFoundError
from app.cases.tasks import REVIEW_TASK_KEY
from mckesson_db.access import TenantScope
from mckesson_db.constants import (
    PROVIDER_SOLUTIONS_TENANT_CODE,
    PROVIDER_SOLUTIONS_TENANT_UID,
    SES_TENANT_CODE,
    SES_TENANT_UID,
)
from mckesson_logging import get_logger
from shared_api import (
    CaseHealth,
    CaseOutcome,
    CasePriority,
    CaseStatus,
    PacketStatus,
    StaffRole,
    TaskStatus,
    WaitingOnParty,
    WorkFunction,
)

log = get_logger(__name__)

FIXTURE = Path(__file__).with_name("mock_cases.json")
# Case Details only: the customer's people and the pricing proposal of each mock case, by case id.
DETAILS_FIXTURE = Path(__file__).with_name("mock_case_details.json")


def _days(today: date, n: int) -> date:
    return today + timedelta(days=n)


def _next_action_due(today: date, issues: list[dict[str, Any]]) -> date | None:
    """The earliest deadline among the case's open issues (each is due `limitDays` after it was
    opened); None when the case has none. A real source supplies the date itself."""
    due = [_days(today, int(i["limitDays"]) - int(i["openedDays"])) for i in issues]
    return min(due) if due else None


def _access(raw: dict[str, Any], days_in_queue: int) -> CustomerAccess:
    """The customer's invitation and account. The fixture may say when the invitation went out
    and when the customer last signed in; otherwise both follow from the case's age."""
    invitation = InvitationState(raw.get("invitation", "not_sent"))
    account = AccountState(raw.get("account", "not_created"))
    invited = None if invitation is InvitationState.not_sent else days_in_queue + 2
    signed_in = min(days_in_queue, 1) if account is AccountState.active else None
    return CustomerAccess(
        invitation=invitation,
        account=account,
        invited_days_ago=raw.get("invitedDaysAgo", invited),
        signed_in_days_ago=raw.get("signedInDaysAgo", signed_in),
    )


def _slug(text: str) -> str:
    return "-".join("".join(ch if ch.isalnum() else " " for ch in text.lower()).split())


def _reach(case_id: str, practice: str, raw: dict[str, Any]) -> tuple[str, str]:
    """A made-up address and number for a mock primary contact, unless the fixture gives them:
    a reserved `.example` domain and a 555-01xx number, so neither can reach a real person."""
    name = _slug(raw["name"].removeprefix("Dr. ")).replace("-", ".")
    digits = "".join(ch for ch in case_id if ch.isdigit())[-2:].rjust(2, "0")
    return (
        raw.get("email") or f"{name}@{_slug(practice)}.example",
        raw.get("phone") or f"+1-312-555-01{digits}",
    )


def _contacts(case_id: str, practice: str, raw: list[dict[str, Any]]) -> tuple[ContactRecord, ...]:
    """The customer's people; the first is the primary contact (the one staff email or call)."""
    reach = _reach(case_id, practice, raw[0]) if raw else (None, None)
    return tuple(
        ContactRecord(
            id=f"{case_id}-contact-{n}",
            name=c["name"],
            title=c.get("title"),
            access=ContactAccess(c["access"]) if n and c.get("access") else None,
            access_days_ago=c.get("accessDaysAgo"),
            last_action=c.get("lastAction"),
            last_action_hours_ago=c.get("lastActionHoursAgo"),
            email=reach[0] if n == 0 else c.get("email"),
            phone=reach[1] if n == 0 else c.get("phone"),
        )
        for n, c in enumerate(raw)
    )


# Fixture tenant codes. A record with no "tenant" belongs to Provider Solutions, which owns the
# cases of phase 1 (ADR-0008).
_TENANTS = {
    PROVIDER_SOLUTIONS_TENANT_CODE: PROVIDER_SOLUTIONS_TENANT_UID,
    SES_TENANT_CODE: SES_TENANT_UID,
}


def _tenant(raw: dict[str, Any]) -> uuid.UUID:
    return _TENANTS[raw.get("tenant", PROVIDER_SOLUTIONS_TENANT_CODE)]


def _case(raw: dict[str, Any], today: date) -> CaseRecord:
    waiting = raw["waiting"]
    blocker = raw.get("blocker")
    access = raw.get("access", {})
    credit = raw.get("credit", {})
    gpo = raw.get("gpo", {})
    mdm = raw.get("mdm", {})
    closed = raw.get("closedDaysAgo")
    return CaseRecord(
        tenant_uid=_tenant(raw),
        id=raw["id"],
        number=raw["number"],
        practice=raw["practice"],
        specialty=raw["specialty"],
        priority=CasePriority(raw["priority"]),
        estimated_value=float(raw["estimatedValue"]),
        owner_id=raw.get("ownerId"),
        sales_rep_id=raw["salesRepId"],
        status=CaseStatus(raw["status"]),
        health=CaseHealth(raw["health"]),
        go_live=_days(today, raw["goLiveInDays"]),
        next_action_due=_next_action_due(today, raw.get("issues", [])),
        days_in_queue=raw["daysInQueue"],
        stages={WorkFunction(k): int(v) for k, v in raw["stages"].items()},
        waiting_party=WaitingOnParty(waiting["party"]),
        waiting_team=WorkFunction(waiting["team"]) if waiting.get("team") else None,
        reassigned=bool(raw.get("reassigned", False)),
        sla_paused=bool(raw.get("slaPaused", False)),
        blocker=Blocker(WorkFunction(blocker["team"]), blocker["text"]) if blocker else None,
        stalled_hours=int(raw.get("stalledHours", 0)),
        issues=[
            CaseIssue(
                kind=IssueKind(i["kind"]),
                reason=i["reason"],
                opened_days=i["openedDays"],
                limit_days=i["limitDays"],
                team=WorkFunction(i["team"]) if i.get("team") else None,
            )
            for i in raw.get("issues", [])
        ],
        missing_documents=list(raw.get("missingDocuments", [])),
        documents_received=int(raw.get("documentsReceived", 0)),
        documents_total=int(raw.get("documentsTotal", 0)),
        data_fields=int(raw.get("dataFields", 0)),
        access=_access(access, int(raw["daysInQueue"])),
        credit=CreditInfo(
            ready=bool(credit.get("ready", False)),
            decision=CreditDecision(credit.get("decision", "none")),
            review_started=bool(credit.get("reviewStarted", False)),
            decided_days_ago=credit.get("decidedDaysAgo"),
        ),
        gpo=GpoInfo(
            ready=bool(gpo.get("ready", False)),
            done=bool(gpo.get("done", False)),
            enrollment=Enrollment(gpo.get("enrollment", "not_started")),
            packets=[(m, PacketStatus(s)) for m, s in gpo.get("packets", [])],
        ),
        mdm=MdmInfo(
            ready=bool(mdm.get("ready", False)),
            done=bool(mdm.get("done", False)),
            handoff=Handoff(mdm["handoff"]) if mdm.get("handoff") else None,
            owner_id=mdm.get("ownerId"),
        ),
        release_issues=int(raw.get("releaseIssues", 0)),
        archived=CaseOutcome(raw["archived"]) if raw.get("archived") else None,
        closed_on=_days(today, -closed) if closed is not None else None,
    )


# Where a mock record opens: a made-up Salesforce host (`.example` resolves nowhere). A real
# source returns the record's own address.
MOCK_SALESFORCE = "https://salesforce.mckesson.example/lightning/r"


def _record(label: str, kind: str, value: str | None, key: str | None = None) -> SystemRecord:
    """A record of the system of record, linked to where it opens once it exists. `key`: what
    names it in the address when `value` is not its number (a pricing proposal shows its state)."""
    if value is None:
        return SystemRecord(label)
    return SystemRecord(label, value, f"{MOCK_SALESFORCE}/{kind}/{key or value}/view")


class MockCaseSource:
    name = "mock"

    def __init__(
        self,
        fixture: Path = FIXTURE,
        *,
        today: date | None = None,
        persona_fallback: bool = True,
    ) -> None:
        # Someone who holds a role but is not in the fixture acts as that role's persona, so the
        # dashboard has data for them. Off, they have no staff record (the API answers 403).
        self._persona_fallback = persona_fallback
        raw = json.loads(fixture.read_text(encoding="utf-8"))
        day = today or datetime.now(UTC).date()
        self._staff = [
            StaffRecord(
                id=s["id"],
                name=s["name"],
                email=s["email"],
                roles=tuple(StaffRole(r) for r in s["roles"]),
                tenant_uid=_tenant(s),
            )
            for s in raw["staff"]
        ]
        self._by_id = {s.id: s for s in self._staff}
        self._personas = {StaffRole(r): self._by_id[i] for r, i in raw["personas"].items()}
        self._cases = [_case(c, day) for c in raw["cases"]]
        self._incoming = [
            IncomingRecord(
                id=i["id"],
                practice=i["practice"],
                owner_id=i.get("ownerId"),
                size=i["size"],
                expected_arrival=_days(day, i["arrivalInDays"]),
                sales_rep_id=i["salesRepId"],
                priority=CasePriority(i["priority"]),
                estimated_value=float(i["estimatedValue"]),
                tenant_uid=_tenant(i),
            )
            for i in raw.get("incoming", [])
        ]
        self._synced = datetime.now(UTC) - timedelta(minutes=int(raw["lastSyncedMinutesAgo"]))
        # "Now" for the activity history: the real time, or noon of a fixed `today` (tests).
        self._now = datetime.now(UTC) if today is None else datetime.combine(day, time(12), UTC)
        self._details: dict[str, dict[str, Any]] = json.loads(
            DETAILS_FIXTURE.read_text(encoding="utf-8")
        )["cases"]
        self._fixed_now = today is not None
        # When each case was created (noon, so the day is the same wherever the page is read):
        # worked out once, so a release, which restarts the days in the queue, does not move it.
        self._created = {
            c.id: (self._now - timedelta(days=c.days_in_queue + 3)).replace(hour=12, minute=0)
            for c in self._cases
        }
        # Tasks (see `app.cases.mock_tasks`): the facts the engine would know, the engine tasks
        # answered here (done, newest last) and how often each was.
        self._facts: dict[str, set[str]] = {
            cid: set(d.get("engineFacts", [])) for cid, d in self._details.items()
        }
        self._task_log: dict[str, list[TaskRecord]] = {}
        self._answered: dict[str, dict[str, int]] = {}
        # What was done on a case since the API started (the rest of the history is worked out
        # from the case's state).
        self._log: dict[str, list[ActivityRecord]] = {}
        # Sales' review of each case that waits for its release.
        self._reviews: dict[str, ReleaseReview] = {
            c.id: _review(c, self._details.get(c.id, {}))
            for c in self._cases
            if c.status is CaseStatus.ready_for_review
        }
        for c in self._cases:
            if c.id in self._reviews:
                c.release_issues = len(self._reviews[c.id].issues)
        self._lock = asyncio.Lock()

    # Reads hand out copies, so a caller can never change the store by accident.

    async def staff(self) -> Sequence[StaffRecord]:
        return list(self._staff)

    async def cases(self, scope: TenantScope) -> Sequence[CaseRecord]:
        return [c for c in copy.deepcopy(self._cases) if scope.allows(c.tenant_uid)]

    async def incoming(self) -> Sequence[IncomingRecord]:
        return list(self._incoming)

    async def last_synced_at(self) -> datetime | None:
        return self._synced

    async def identify(self, *, role: StaffRole, email: str) -> StaffRecord:
        wanted = email.strip().lower()
        for s in self._staff:
            if s.email.lower() == wanted and role in s.roles:
                return s
        persona = self._personas.get(role) if self._persona_fallback else None
        if persona is None:
            raise StaffNotFoundError(role.value)
        log.info("mock_case_persona_used", role=role.value, persona_id=persona.id)
        return persona

    async def case_extras(self, case_id: str) -> CaseExtras:
        case = copy.deepcopy(self._find(case_id))
        detail = self._details.get(case_id, {})
        created = self._created[case.id]
        number = case.number.removeprefix("OB-")
        credit_sent = case.credit.ready or case.credit.decision is not CreditDecision.none
        return CaseExtras(
            created_on=created.date(),
            contacts=_contacts(case_id, case.practice, detail.get("contacts", [])),
            activity=tuple(
                sorted(
                    [*self._activity(case, created), *self._log.get(case_id, [])],
                    key=lambda a: a.at,
                    reverse=True,
                )
            ),
            records=(
                _record("Opportunity", "Opportunity", f"OPP-{number}"),
                _record(
                    "Pricing proposal", "Quote", detail.get("pricing", "Draft"), f"QUO-{number}"
                ),
                _record("Project", "Project", f"PRJ-{number}"),
                _record("Underwriting case", "Case", f"UW-{number}" if credit_sent else None),
                _record("GPO case", "Case", f"GPO-{number}" if case.gpo.ready else None),
            ),
            mdm_work=self._mdm_work(case, detail.get("mdm", {})),
            release=copy.deepcopy(self._reviews.get(case_id)),
        )

    def _mdm_work(self, case: CaseRecord, raw: dict[str, Any]) -> MdmWork:
        number = case.number.removeprefix("OB-")
        return MdmWork(
            shell=bool(raw.get("shell", False)),
            sap_account=f"SAP-{number}" if case.mdm.done else raw.get("sapAccount"),
            block_removed=case.mdm.done,
            unmet=frozenset(raw.get("unmet", [])),
        )

    def _activity(self, case: CaseRecord, created: datetime) -> list[ActivityRecord]:
        """A plausible history, worked out from the case's state (the fixture holds none).
        Newest first."""
        name = {s.id: s.name for s in self._staff}
        entries: list[tuple[datetime, str, str]] = [
            (created, "System", "Case created from the Salesforce opportunity")
        ]

        def ago(*, days: float = 0, hours: float = 0) -> datetime:
            return max(self._now - timedelta(days=days, hours=hours), created)

        if case.status is not CaseStatus.ready_for_review:
            released_by = name.get(case.sales_rep_id or "", "Sales")
            entries.append((created + timedelta(hours=2), released_by, "Onboarding started"))
        if case.access.invited_days_ago is not None:
            entries.append(
                (
                    ago(days=case.access.invited_days_ago),
                    "System",
                    "Invitation sent to customer",
                )
            )
        if case.access.signed_in_days_ago is not None and case.documents_received:
            entries.append(
                (
                    ago(days=case.access.signed_in_days_ago, hours=3),
                    "Customer",
                    f"Uploaded {case.documents_received} of {case.documents_total} documents",
                )
            )
        for issue in case.issues:
            entries.append(
                (
                    ago(days=issue.opened_days),
                    "System",
                    f"Exception opened: {issue.reason}",
                )
            )
        if case.sla_paused:
            entries.append((ago(hours=36), "System", "SLA clock paused: waiting on customer"))
        if case.credit.decided_days_ago is not None:
            decision = {
                CreditDecision.approved: "Credit approved",
                CreditDecision.declined: "Credit declined",
            }.get(case.credit.decision)
            if decision:
                entries.append((ago(days=case.credit.decided_days_ago), "Credit", decision))
        if case.gpo.enrollment is Enrollment.submitted:
            entries.append((ago(hours=30), "GPO", "Enrollment submitted to the GPO"))
        if case.mdm.handoff is Handoff.in_progress:
            assignee = name.get(case.mdm.owner_id or "", "MDM")
            entries.append((ago(hours=20), "System", f"MDM setup assigned to {assignee}"))
        if case.closed_on is not None:
            closed = datetime.combine(case.closed_on, time(16), UTC)
            entries.append((closed, "System", "Case closed"))
        entries.sort(key=lambda e: e[0], reverse=True)
        return [
            ActivityRecord(id=f"{case.id}-act-{n}", at=at, actor=actor, text=text)
            for n, (at, actor, text) in enumerate(entries)
        ]

    def _find(self, case_id: str) -> CaseRecord:
        for c in self._cases:
            if c.id == case_id:
                return c
        raise CaseNotFoundError(case_id)

    async def assign_owner(
        self, case_id: str, owner_id: str, *, actor_id: str, assigner: TenantScope | None = None
    ) -> CaseRecord:
        async with self._lock:
            case = self._find(case_id)
            self._assign(case, owner_id, assigner)
            return copy.deepcopy(case)

    def _assign(self, case: CaseRecord, owner_id: str, assigner: TenantScope | None = None) -> None:
        """Set the owner, under the lock. Checked again here: the case may have closed since the
        route looked at it."""
        if not is_live(case):
            raise CaseActionRefusedError("not_live")
        owner = self._by_id.get(owner_id)
        if (
            owner is None
            or StaffRole.onboarding_specialist not in owner.roles
            # A case is worked inside the tenant that owns it.
            or not owner.assignable_in(case.tenant_uid, assigner)
        ):
            raise CaseActionRefusedError("unknown_assignee")
        case.owner_id = owner.id
        case.reassigned = False
        if case.blocker and case.blocker.text == "No owner assigned":
            case.blocker = None
            case.stalled_hours = 0

    async def release(self, case_id: str, *, actor_id: str) -> CaseRecord:
        async with self._lock:
            case = self._find(case_id)
            # "Start onboarding" on the dashboard answers Sales' review task as the engine would.
            # Found before the release: once released, the review is no longer open.
            review = next((t for t in self._open_tasks(case) if t.key == REVIEW_KEY), None)
            # No open review: the case is closed (cancelled at the review), released already, or
            # something comes first (a mandatory field is missing, a lookup failed). The release
            # is the review's answer, so without the review there is nothing to release.
            if is_closed(case):
                raise CaseActionRefusedError("not_live")
            if review is None and case.status is CaseStatus.ready_for_review:
                raise CaseActionRefusedError("review_not_open")
            self._release(case, actor_id)
            if review is not None:
                self._record(case, review, ENGINE_TASKS[REVIEW_KEY].answers[0], actor_id, None)
            return copy.deepcopy(case)

    def _release(self, case: CaseRecord, actor_id: str) -> None:
        if case.status is not CaseStatus.ready_for_review or is_closed(case):
            raise CaseActionRefusedError("not_ready_for_review")
        # Whose case it is, checked again here with the change: the rep of this case, working
        # in the tenant that owns it.
        actor = self._by_id.get(actor_id)
        if actor is None or case.sales_rep_id != actor.id or actor.tenant_uid != case.tenant_uid:
            raise CaseActionRefusedError("not_your_case")
        # Released, the case is In Progress at once (WF v2): the invitation goes out in the
        # same step, and the Team Lead assigns an owner alongside, with nothing waiting on it.
        # What the case waits for is the customer activating their invitation.
        case.status = CaseStatus.in_progress
        case.days_in_queue = 0
        # The review stays on record (what was resolved, overridden and preset); the page stops
        # showing it once the case is released (`detail.release_review`).
        case.release_issues = 0
        case.waiting_party = WaitingOnParty.customer
        case.waiting_team = WorkFunction.customer
        # Starting onboarding invites the customer. The mock only records that the invitation
        # went out (no email is sent from here); an invitation already out or accepted stays.
        if case.access.invitation in (InvitationState.not_sent, InvitationState.expired):
            case.access.invitation = InvitationState.sent
            case.access.invited_days_ago = 0

    # ── tasks ─────────────────────────────────────────────────────────────────────────────────

    def _clock(self) -> datetime:
        return self._now if self._fixed_now else datetime.now(UTC)

    def _all_tasks(self, case: CaseRecord) -> list[TaskRecord]:
        names = {s.id: s.name for s in self._staff}
        raised = raised_tasks(
            case,
            facts=self._facts.get(case.id, set()),
            answered=self._answered.get(case.id, {}),
            names=names,
            now=self._now,
        )
        everything = self._task_log.get(case.id, []) + raised
        return sorted(everything, key=lambda t: t.created_at)

    def _open_tasks(self, case: CaseRecord) -> list[TaskRecord]:
        return [t for t in self._all_tasks(case) if t.status in _OPEN]

    async def task_cases(self, role: StaffRole) -> Collection[str]:
        return frozenset(
            c.id
            for c in self._cases
            if not is_closed(c) and any(t.role == role.value for t in self._open_tasks(c))
        )

    async def visible_case_ids(self, case_id: str | None = None) -> Collection[str] | None:
        return None  # the mock has no task rules: every case of the caller's tenants stays

    async def tasks(self, case_id: str) -> Sequence[TaskRecord]:
        return self._all_tasks(self._find(case_id))

    def _task(self, case: CaseRecord, task_id: str) -> TaskRecord:
        for t in self._all_tasks(case):
            if t.id == task_id:
                return t
        raise CaseNotFoundError(task_id)

    async def answer_task(
        self,
        case_id: str,
        task_id: str,
        *,
        answer: str,
        actor_id: str,
        note: str | None = None,
        values: Mapping[str, str] | None = None,
        owner_id: str | None = None,
    ) -> TaskRecord:
        async with self._lock:
            case = self._find(case_id)
            task = self._task(case, task_id)
            # Checked again here, with the change: the task or the case may have closed since
            # the route looked at them.
            if task.status not in _OPEN:
                raise CaseActionRefusedError("task_not_open")
            if is_closed(case):
                raise CaseActionRefusedError("not_live")
            chosen = next((a for a in task.answers if a.status == answer), None)
            if chosen is None:
                raise CaseActionRefusedError("unknown_answer")
            # The same checks, in the same order, as the runner's approve.
            if chosen.requires_note and not (note and note.strip()):
                raise CaseActionRefusedError("note_required")
            if chosen.ask_owner and not owner_id:
                raise CaseActionRefusedError("owner_required")
            given = values or {}
            if any(not (given.get(f) or "").strip() for f in chosen.ask_values):
                raise CaseActionRefusedError("answer_needs_value")
            self._apply(case, task, chosen, actor_id, owner_id)
            return self._record(case, task, chosen, actor_id, note)

    def _apply(
        self,
        case: CaseRecord,
        task: TaskRecord,
        chosen: TaskAnswerDef,
        actor_id: str,
        owner_id: str | None,
    ) -> None:
        """What the answer's event does to the case, as the engine's step would."""
        facts = self._facts.setdefault(case.id, set())
        event = chosen.event
        # `values` (the corrected fields, an ignored lookup's status) are checked and then dropped:
        # the mock keeps no customer data to write them to.
        if event == "command_center.case.released":
            self._release(case, actor_id)
        elif event == CANCELLED:
            case.archived = CaseOutcome.cancelled
            case.closed_on = self._clock().date()
        elif event == "command_center.case.assigned" and owner_id:
            try:
                self._assign(case, owner_id)
            except CaseActionRefusedError as exc:
                if exc.reason == "unknown_assignee":
                    raise CaseActionRefusedError("owner_not_allowed") from None
                raise
        elif event in (
            "command_center.customer_data.corrected",
            "command_center.mandatory_fields.overridden",
        ):
            facts.discard(MANDATORY_MISSING)  # "run the lookups again" leaves nothing to clear
        elif event in ("onboard.setup.restarted", "adapters.lookup.responded"):
            # The mock's lookup succeeds when retried; ignoring it lets the case go on. Only the
            # lookup this task is about: another one that failed keeps its own task.
            for system, key in LOOKUP_TASK.items():
                if key == task.key:
                    facts.discard(lookup_failed_fact(system))
        elif event == "command_center.invitation.resend_requested":
            if case.access.account is AccountState.provisioning_failed:
                case.access.account = AccountState.not_activated
            case.access.invitation = InvitationState.sent
            case.access.invited_days_ago = 0
        elif event == "command_center.shell_account.created":
            facts.add(SHELL_CREATED)

    def _record(
        self,
        case: CaseRecord,
        task: TaskRecord,
        chosen: TaskAnswerDef,
        actor_id: str,
        note: str | None,
    ) -> TaskRecord:
        actor = self._by_id.get(actor_id)
        done = dataclasses.replace(
            task,
            status=TaskStatus.done.value,
            outcome=chosen.label,
            completed_by=actor.name if actor else None,
            completed_at=self._clock(),
            note=(note or "").strip() or task.note,
        )
        counts = self._answered.setdefault(case.id, {})
        counts[task.key] = counts.get(task.key, 0) + 1
        self._task_log.setdefault(case.id, []).append(done)
        return done

    # ── history ───────────────────────────────────────────────────────────────────────────────

    def _log_entry(
        self,
        case: CaseRecord,
        actor: str,
        text: str,
    ) -> ActivityRecord:
        """One more entry in the case's history."""
        entries = self._log.setdefault(case.id, [])
        entry = ActivityRecord(
            id=f"{case.id}-log-{len(entries)}",
            at=self._clock(),
            actor=actor,
            text=text,
        )
        entries.append(entry)
        return entry

    # ── Sales' review before the release ──────────────────────────────────────────────────────

    def _reviewing(self, case_id: str, actor_id: str) -> tuple[CaseRecord, ReleaseReview]:
        """The case and its review, if it still waits for its release and the actor is its rep
        (in the tenant that owns it). Under the lock."""
        case = self._find(case_id)
        if case.status is not CaseStatus.ready_for_review or case.archived is not None:
            raise CaseActionRefusedError("not_ready_for_review")
        actor = self._by_id.get(actor_id)
        if actor is None or case.sales_rep_id != actor.id or actor.tenant_uid != case.tenant_uid:
            raise CaseActionRefusedError("not_your_case")
        review = self._reviews.get(case_id)
        if review is None:
            raise CaseNotFoundError(case_id)
        return case, review

    async def settle_release_issue(
        self,
        case_id: str,
        issue_id: str,
        *,
        actor_id: str,
        override: bool,
        use_external: bool = False,
        note: str | None = None,
    ) -> CaseRecord:
        async with self._lock:
            case, review = self._reviewing(case_id, actor_id)
            issue = next((i for i in review.issues if i.id == issue_id), None)
            row = next((f for f in review.fields if issue and f.label == issue.field), None)
            if issue is None or row is None:
                raise CaseNotFoundError(issue_id)
            if issue.settled:
                raise CaseActionRefusedError("already_settled")
            said = (note or "").strip()
            if override:
                issue.settled, issue.note = "overridden", said
            else:
                value = row.external if use_external else row.opportunity
                row.opportunity = row.external = value
                issue.settled = "resolved"
                issue.note = f"Using {value}" + (f". {said}" if said else "")
            case.release_issues = sum(1 for i in review.issues if not i.settled)
            actor = self._by_id[actor_id].name
            verb = "Overrode" if override else "Resolved"
            self._log_entry(case, actor, f"{verb} review issue: {issue.field}")
            return copy.deepcopy(case)

    async def change_release_config(
        self, case_id: str, key: str, *, actor_id: str, value: str, reason: str
    ) -> CaseRecord:
        async with self._lock:
            case, review = self._reviewing(case_id, actor_id)
            item = next((k for k in review.config if k.key == key), None)
            if item is None:
                raise CaseNotFoundError(key)
            if value not in item.options:
                raise CaseActionRefusedError("unknown_value")
            item.value = value
            # The reason stays with the review, for Sales. The history every role reads says
            # only which setting changed.
            item.reason = reason.strip()
            self._log_entry(case, self._by_id[actor_id].name, f"Changed {item.label}")
            return copy.deepcopy(case)


_OPEN = (TaskStatus.open.value, TaskStatus.in_progress.value)


def _review(case: CaseRecord, detail: dict[str, Any]) -> ReleaseReview:
    """Sales' review of a case: from the fixture (`release` in mock_case_details.json), else a
    plain one made from the case, with nothing that differs. Not real data."""
    raw = detail.get("release")
    if raw is None:
        contact = (detail.get("contacts") or [{}])[0].get("name", "–")
        return ReleaseReview(
            fields=[
                ReleaseFieldRecord("Legal name", case.practice, case.practice, "LexisNexis"),
                ReleaseFieldRecord("DBA", case.practice, case.practice, "LexisNexis"),
                ReleaseFieldRecord("Number of locations", "1", "1", "LexisNexis"),
                ReleaseFieldRecord("Primary contact", contact, contact, "Salesforce opportunity"),
            ],
            config=_config({}, case.specialty),
        )
    return ReleaseReview(
        fields=[
            ReleaseFieldRecord(f["label"], f["opportunity"], f["external"], f["source"])
            for f in raw["fields"]
        ],
        issues=[ReleaseIssueRecord(i["id"], i["field"], i["text"]) for i in raw.get("issues", [])],
        config=_config(raw.get("config", {}), case.specialty),
    )


def _config(chosen: dict[str, str], specialty: str) -> list[ReleaseConfigRecord]:
    """The onboarding settings the system presets from the opportunity (prototype)."""
    settings: tuple[tuple[str, str, tuple[str, ...]], ...] = (
        (
            "segment",
            "Customer segment",
            (f"{specialty} · single site", f"{specialty} · multi-site"),
        ),
        (
            "documents",
            "Document requirements",
            ("Standard + Credit + GPO", "Standard + Credit", "Standard only"),
        ),
        (
            "regulatory",
            "Regulatory verification",
            ("State license (human review)", "State license + DEA (human review)"),
        ),
        ("gpo", "GPO enrollment", ("Required", "Not required")),
    )
    return [
        ReleaseConfigRecord(key, label, chosen.get(key, options[0]), options)
        for key, label, options in settings
    ]


# The Sales review of step 1: its first answer is the release.
REVIEW_KEY = REVIEW_TASK_KEY
