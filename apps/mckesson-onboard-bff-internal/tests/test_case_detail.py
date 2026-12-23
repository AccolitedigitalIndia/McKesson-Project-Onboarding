"""Command Center "Case Details": which cases a role may open and what it sees of them."""

from __future__ import annotations

from datetime import UTC, datetime

import pytest
from app.cases.detail import build_case_detail
from app.cases.mock_source import MockCaseSource
from app.cases.records import AccountState
from mckesson_db.permission_matrix import ROLES
from shared_api import AttentionKind, CaseAttentionItem, CaseDetailResponse, StaffRole
from testing.scope import EVERYTHING
from testing.staff_client import (
    LEAD,
    MDM,
    SALES,
    SPECIALIST,
    TODAY,
    client_for,
)

pytestmark = pytest.mark.usefixtures("fresh_cases")

CREDIT = "underwriting@mckesson.example"
GPO = "gpo.specialist@mckesson.example"
NOW = datetime(2026, 12, 4, 12, tzinfo=UTC)

S, L = StaffRole.onboarding_specialist, StaffRole.onboarding_team_lead
SALES_ROLE, CREDIT_ROLE = StaffRole.bd_sales_ae, StaffRole.credit_specialist
GPO_ROLE, MDM_ROLE = StaffRole.gpo_specialist, StaffRole.mdm_specialist


@pytest.fixture
def source() -> MockCaseSource:
    return MockCaseSource(today=TODAY)


async def _detail(
    source: MockCaseSource, role: StaffRole, case_id: str, email: str = "someone@example.test"
) -> CaseDetailResponse:
    case = next(c for c in await source.cases(EVERYTHING) if c.id == case_id)
    return build_case_detail(
        role=role,
        me=await source.identify(role=role, email=email),
        staff=await source.staff(),
        case=case,
        extras=await source.case_extras(case_id),
        last_synced_at=await source.last_synced_at(),
        permissions=ROLES[role.value],
        now=NOW,
    )


# ── who may open a case ───────────────────────────────────────────────────────────────────────


def test_a_specialist_opens_their_own_case() -> None:
    body = client_for(SPECIALIST, S).get("/api/cases/c05", params={"role": S.value}).json()
    assert body["role"] == S.value
    assert body["case"]["practice"] == "Lakeshore Orthopedics"
    assert body["readOnly"] is False


def test_a_case_outside_the_roles_tabs_is_not_found() -> None:
    # c11 is another specialist's; the matrix gives a specialist no team view.
    assert client_for(SPECIALIST, S).get("/api/cases/c11").status_code == 404
    # c11 belongs to another sales rep.
    assert client_for(SALES, SALES_ROLE).get("/api/cases/c11").status_code == 404
    assert client_for(SPECIALIST, S).get("/api/cases/nope").status_code == 404


def test_a_function_role_opens_only_cases_ready_for_it() -> None:
    credit = client_for(CREDIT, CREDIT_ROLE)
    assert credit.get("/api/cases/c04").status_code == 200  # in credit review
    assert credit.get("/api/cases/c05").status_code == 404  # still with the customer
    mdm = client_for(MDM, MDM_ROLE)
    assert mdm.get("/api/cases/c06").status_code == 200
    # Not handed to MDM yet, but it has MDM's step 2 task (the shell account): it opens.
    assert mdm.get("/api/cases/c05").status_code == 200
    assert mdm.get("/api/cases/c12").status_code == 404  # before its release: no task for MDM


def test_a_role_the_caller_does_not_hold_is_refused() -> None:
    res = client_for(SPECIALIST, S).get("/api/cases/c05", params={"role": L.value})
    assert res.status_code == 403


def test_with_no_role_named_the_case_opens_in_the_first_role_that_sees_it() -> None:
    # Someone who is both a specialist and in MDM. c19 is another specialist's case that is with
    # MDM, so only their MDM role sees it.
    body = client_for(MDM, S, MDM_ROLE).get("/api/cases/c19").json()
    assert body["role"] == MDM_ROLE.value


# ── what each role sees ───────────────────────────────────────────────────────────────────────


async def test_specialist_sees_issues_customer_items_and_all_three_functions(
    source: MockCaseSource,
) -> None:
    d = await _detail(source, S, "c05", SPECIALIST)
    kinds = [a.kind.value for a in d.attention]
    assert "waiting_on_customer" in kinds
    assert {"issue", "overdue_issue"} & set(kinds)
    assert d.attention[0].next is (d.next_step is not None)
    assert [h.function.value for h in d.handoff] == ["credit", "gpo", "mdm"]
    assert d.contacts is not None and d.contacts[0].primary
    assert d.waiting.party.value == "customer" and d.waiting.sla_paused
    assert len(d.recent_activity) <= 3
    assert d.dates.last_updated_at == d.recent_activity[0].at


async def test_function_roles_see_their_own_function_and_no_customer_people(
    source: MockCaseSource,
) -> None:
    for role, case_id, fn in (
        (CREDIT_ROLE, "c04", "credit"),
        (GPO_ROLE, "c17", "gpo"),
        (MDM_ROLE, "c06", "mdm"),
    ):
        d = await _detail(source, role, case_id)
        assert d.contacts is None
        assert [h.function.value for h in d.handoff] == [fn]


async def test_sales_follows_progress_without_the_milestones(source: MockCaseSource) -> None:
    d = await _detail(source, SALES_ROLE, "c12", SALES)
    assert d.handoff == []
    assert d.contacts is not None
    assert d.contacts[0].access.value == "not_invited"
    assert d.next_step is not None and d.attention[0].next


async def test_next_step_only_when_the_action_is_the_viewers(source: MockCaseSource) -> None:
    # Credit asked Onboarding for information: nothing for Credit to do.
    waiting = await _detail(source, CREDIT_ROLE, "c16")
    assert waiting.next_step is None
    assert waiting.attention[0].kind.value == "waiting_on_team"
    # A closed case has no next step for anyone.
    closed = await _detail(source, S, "a01", SPECIALIST)
    assert closed.next_step is None and closed.read_only
    assert closed.notices[0].tone.value == "success"
    assert closed.attention == []


async def test_another_specialists_case_is_read_only(source: MockCaseSource) -> None:
    d = await _detail(source, S, "c11", SPECIALIST)
    assert d.read_only and d.next_step is None
    assert d.notices[0].title.startswith("Read-only")


async def test_a_risk_colours_the_bar_only_for_those_who_must_act(
    source: MockCaseSource,
) -> None:
    # c05: a data discrepancy for Onboarding to resolve.
    mine = {
        p.function.value: p for p in (await _detail(source, S, "c05", SPECIALIST)).function_progress
    }
    assert mine["customer"].tone.value in ("amber", "red")
    theirs = {
        p.function.value: p
        for p in (await _detail(source, SALES_ROLE, "c05", SALES)).function_progress
    }
    assert theirs["customer"].tone.value == "default"
    assert "nothing for you to do" in (theirs["customer"].note or "")
    lead = {p.function.value: p for p in (await _detail(source, L, "c05", LEAD)).function_progress}
    assert lead["customer"].tone.value in ("amber", "red")


async def test_handoff_milestones_mark_the_next_one(source: MockCaseSource) -> None:
    d = await _detail(source, S, "c05", SPECIALIST)
    credit = d.handoff[0]
    states = [s.state.value for s in credit.steps]
    assert states.count("current") == 1
    assert states.index("current") == credit.done
    assert credit.status.value in ("not_started", "in_progress")
    # A credit decline blocks the Credit card.
    declined = await _detail(source, S, "a02", SPECIALIST)
    assert declined.handoff[0].status.value == "declined"


async def test_the_primary_contacts_details_go_only_to_roles_that_see_the_customers_people(
    source: MockCaseSource,
) -> None:
    d = await _detail(source, S, "c05", SPECIALIST)
    assert d.contacts is not None
    primary, *others = d.contacts
    # Made up, and unable to reach anyone: a reserved domain and a 555-01xx number.
    assert primary.email == "dana.lee@lakeshore-orthopedics.example"
    assert primary.phone == "+1-312-555-0105"
    assert all(p.email is None and p.phone is None for p in others)
    # A function role does not get the customer's people, so no way to reach them either.
    credit = await _detail(source, StaffRole.credit_specialist, "c04", CREDIT)
    assert credit.contacts is None
    sent = credit.model_dump_json(by_alias=True)
    assert "@" not in sent and "555" not in sent


def test_the_response_matches_the_shared_model() -> None:
    body = client_for(LEAD, L).get("/api/cases/c13", params={"role": L.value}).json()
    detail = CaseDetailResponse.model_validate(body)
    assert detail.case.owner is None
    assert detail.attention[0].kind.value == "unassigned"


async def test_the_function_milestones_are_the_ones_of_the_workflow_release(
    source: MockCaseSource,
) -> None:
    d = await _detail(source, S, "c05", SPECIALIST)
    labels = {h.function.value: [s.label for s in h.steps] for h in d.handoff}
    assert labels["credit"] == [
        "Customer intake complete",
        "Credit documents received",
        "Ready for credit review",
        "Credit review in-progress",
        "Credit decision complete",
    ]
    assert labels["gpo"] == [
        "Customer intake complete",
        "GPO enrollment form signed",
        "Manufacturer declarations signed",
        "GPO enrollment complete",
        "Manufacturer responses received",
    ]
    assert labels["mdm"] == [
        "Customer intake complete",
        "Shell account requested",
        "Shell account created",
        "Credit complete",
        "Pricing complete",
        "Ordering block removed",
    ]


async def test_a_shell_account_milestone_a_case_does_not_need_is_not_counted(
    source: MockCaseSource,
) -> None:
    mdm = (await _detail(source, S, "c05", SPECIALIST)).handoff[2]
    shell = [s for s in mdm.steps if s.label.startswith("Shell account")]
    assert [s.note for s in shell] == ["Not needed for this case"] * 2
    assert all(s.state.value == "todo" for s in shell)
    assert mdm.total == 4
    assert [s.state.value for s in mdm.steps].count("current") <= 1


async def test_every_record_that_exists_links_to_where_it_opens(source: MockCaseSource) -> None:
    d = await _detail(source, S, "c05", SPECIALIST)
    assert d.records, "the case has records"
    for record in d.records:
        # A record not created yet has no number and nowhere to open.
        assert bool(record.url) is bool(record.value)
        if record.url:
            assert record.url.startswith("https://")


async def test_only_a_customer_access_problem_with_a_task_links_to_the_tasks(
    source: MockCaseSource,
) -> None:
    """The failed account and the expired invitation each have a step 2 task; a locked account
    has none, so the page is not told to link it to the Tasks page. Nor is an open issue."""

    async def access_item(state: AccountState) -> CaseAttentionItem:
        case = source._find("c01")
        case.access.account = state
        d = await _detail(source, S, "c01")
        return next(a for a in d.attention if a.kind is AttentionKind.customer_access)

    assert (await access_item(AccountState.provisioning_failed)).has_task is True
    assert (await access_item(AccountState.locked)).has_task is False
    issues = (await _detail(source, S, "c05")).attention
    assert not any(a.has_task for a in issues if a.kind is AttentionKind.issue)
