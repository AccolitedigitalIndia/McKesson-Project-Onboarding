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
import json
import uuid
from collections.abc import Sequence
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any

from app.cases.records import (
    AccountState,
    Blocker,
    CaseIssue,
    CaseRecord,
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
    StaffRecord,
)
from app.cases.rules import is_live
from app.cases.source import CaseActionRefusedError, CaseNotFoundError, StaffNotFoundError
from mckesson_db.constants import (
    PROVIDER_SOLUTIONS_TENANT_CODE,
    PROVIDER_SOLUTIONS_TENANT_UID,
    SES_TENANT_CODE,
    SES_TENANT_UID,
)
from onboard_logging import get_logger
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

log = get_logger(__name__)

FIXTURE = Path(__file__).with_name("mock_cases.json")


def _days(today: date, n: int) -> date:
    return today + timedelta(days=n)


def _next_action_due(today: date, issues: list[dict[str, Any]]) -> date | None:
    """The earliest deadline among the case's open issues (each is due `limitDays` after it was
    opened); None when the case has none. A real source supplies the date itself."""
    due = [_days(today, int(i["limitDays"]) - int(i["openedDays"])) for i in issues]
    return min(due) if due else None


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
        access=CustomerAccess(
            invitation=InvitationState(access.get("invitation", "not_sent")),
            account=AccountState(access.get("account", "not_created")),
        ),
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
        self._lock = asyncio.Lock()

    # Reads hand out copies, so a caller can never change the store by accident.

    async def staff(self) -> Sequence[StaffRecord]:
        return list(self._staff)

    async def cases(self) -> Sequence[CaseRecord]:
        return copy.deepcopy(self._cases)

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

    def _find(self, case_id: str) -> CaseRecord:
        for c in self._cases:
            if c.id == case_id:
                return c
        raise CaseNotFoundError(case_id)

    async def assign_owner(self, case_id: str, owner_id: str, *, actor_id: str) -> CaseRecord:
        async with self._lock:
            case = self._find(case_id)
            # Checked again here, inside the lock: the case may have closed since the route
            # looked at it.
            if not is_live(case):
                raise CaseActionRefusedError("not_live")
            owner = self._by_id.get(owner_id)
            if (
                owner is None
                or StaffRole.onboarding_specialist not in owner.roles
                # A case is worked inside the tenant that owns it.
                or owner.tenant_uid != case.tenant_uid
            ):
                raise CaseActionRefusedError("unknown_assignee")
            case.owner_id = owner.id
            case.reassigned = False
            if case.blocker and case.blocker.text == "No owner assigned":
                case.blocker = None
                case.stalled_hours = 0
            return copy.deepcopy(case)

    async def release(self, case_id: str, *, actor_id: str) -> CaseRecord:
        async with self._lock:
            case = self._find(case_id)
            if case.status is not CaseStatus.ready_for_review:
                raise CaseActionRefusedError("not_ready_for_review")
            if case.release_issues:
                raise CaseActionRefusedError("release_issues_open")
            # Whose case it is, checked again here with the change: the rep of this case, working
            # in the tenant that owns it.
            actor = self._by_id.get(actor_id)
            if (
                actor is None
                or case.sales_rep_id != actor.id
                or actor.tenant_uid != case.tenant_uid
            ):
                raise CaseActionRefusedError("not_your_case")
            case.status = CaseStatus.not_started
            case.days_in_queue = 0
            case.waiting_party = WaitingOnParty.mckesson
            case.waiting_team = WorkFunction.onboarding
            # The mock leaves `case.access` as it was: what the launch does to the customer's
            # invitation is the workflow's to decide, not this source's.
            return copy.deepcopy(case)

    async def pick_up_handoff(self, case_id: str, *, actor_id: str) -> CaseRecord:
        async with self._lock:
            case = self._find(case_id)
            if not case.mdm.ready or case.mdm.handoff is not Handoff.awaiting_pickup:
                raise CaseActionRefusedError("not_awaiting_pickup")
            # Who may take it, checked again here with the change: an MDM Specialist working in
            # the tenant that owns the case.
            actor = self._by_id.get(actor_id)
            if (
                actor is None
                or StaffRole.mdm_specialist not in actor.roles
                or actor.tenant_uid != case.tenant_uid
            ):
                raise CaseActionRefusedError("not_permitted")
            case.mdm.handoff = Handoff.picked_up
            case.mdm.owner_id = actor_id
            return copy.deepcopy(case)
