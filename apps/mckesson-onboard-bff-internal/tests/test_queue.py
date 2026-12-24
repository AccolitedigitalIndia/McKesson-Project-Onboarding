"""Command Center "My Queue": role rules over the mock cases, the queue API, dashboard actions
and notifications."""

from __future__ import annotations

import dataclasses

import pytest
from app.cases import reset_case_source
from app.cases.mock_source import MockCaseSource
from app.cases.records import InvitationState, StaffRecord
from app.cases.rules import build_queue, is_closed, tab_cases
from app.cases.source import CaseActionRefusedError
from app.main import app as real_app
from app.routes import queue as queue_routes
from auth_core.session_login import ConfigError
from authz_core import declaration_of
from authz_core.audit import _entries
from mckesson_db.access import TenantInfo
from mckesson_db.constants import (
    PROVIDER_SOLUTIONS_TENANT_UID,
    SES_TENANT_UID,
)
from mckesson_db.permission_matrix import ROLES
from shared_api import QUEUE_STAFF_ROLES, QueueTab, StaffRole
from structlog.testing import capture_logs
from testing.scope import EVERYTHING
from testing.staff_client import (
    CREDIT,
    DUAL,
    GPO,
    LEAD,
    MCKESSON,
    MDM,
    SALES,
    SES,
    SPECIALIST,
    TODAY,
    case,
    client_for,
    tab,
)

pytestmark = pytest.mark.usefixtures("fresh_cases")


# ── role rules ────────────────────────────────────────────────────────────────────────────────


@pytest.fixture
def source() -> MockCaseSource:
    return MockCaseSource(today=TODAY)


async def _queue(
    source: MockCaseSource,
    role: StaffRole,
    email: str = "someone@example.test",
    permissions: frozenset[str] | None = None,
):
    """The role's queue for someone holding what the matrix gives that role (or `permissions`)."""
    me = await source.identify(role=role, email=email)
    return build_queue(
        role=role,
        me=me,
        staff=await source.staff(),
        cases=await source.cases(EVERYTHING),
        incoming=await source.incoming(),
        last_synced_at=await source.last_synced_at(),
        permissions=ROLES[role.value] if permissions is None else permissions,
    )


@pytest.mark.parametrize(
    ("role", "tabs"),
    [
        # No team or cross-team permission in the matrix: no "All Onboarding".
        (StaffRole.onboarding_specialist, ["my_queue", "archived"]),
        (StaffRole.onboarding_team_lead, ["team_overview", "incoming"]),
        (StaffRole.bd_sales_ae, ["start_onboarding", "pending"]),
        (StaffRole.credit_specialist, ["credit_queue"]),
        (StaffRole.gpo_specialist, ["gpo_queue"]),
        (StaffRole.mdm_specialist, ["mdm_queue"]),
    ],
)
async def test_each_role_gets_its_tabs(
    source: MockCaseSource, role: StaffRole, tabs: list[str]
) -> None:
    queue = await _queue(source, role)
    assert [t.id.value for t in queue.tabs] == tabs
    assert queue.tabs[0].case_ids, "every role's first tab has cases in the mock"


async def test_a_specialist_is_sent_only_their_own_cases(source: MockCaseSource) -> None:
    queue = await _queue(source, StaffRole.onboarding_specialist, SPECIALIST)
    me = await source.identify(role=StaffRole.onboarding_specialist, email=SPECIALIST)
    owners = {c.id: c.owner_id for c in await source.cases(EVERYTHING)}
    assert queue.cases, "the mock gives the specialist cases"
    assert {owners[c.id] for c in queue.cases} == {me.id}


@pytest.mark.parametrize("code", ["queue.view_team", "case.view_cross_team"])
async def test_a_team_permission_opens_all_onboarding(source: MockCaseSource, code: str) -> None:
    held = ROLES["onboarding.specialist"] | {code}
    queue = await _queue(source, StaffRole.onboarding_specialist, SPECIALIST, held)
    assert [t.id.value for t in queue.tabs] == ["my_queue", "all_onboarding", "archived"]
    me = await source.identify(role=StaffRole.onboarding_specialist, email=SPECIALIST)
    owners = {c.id: c.owner_id for c in await source.cases(EVERYTHING)}
    assert {owners[c.id] for c in queue.cases} - {me.id}, "other owners' cases are included"


async def test_a_team_lead_without_team_permissions_sees_no_team_data(
    source: MockCaseSource,
) -> None:
    queue = await _queue(
        source, StaffRole.onboarding_team_lead, LEAD, frozenset({"queue.view_own"})
    )
    assert queue.tabs == [] and queue.cases == [] and queue.incoming == []
    assert queue.assignees == []


def test_a_case_outside_the_callers_tabs_does_not_exist_for_them() -> None:
    """Assigning needs the Team Lead's tabs: with `task.reassign` but no team permission the
    case is a 404, not a change."""
    lead = client_for(LEAD, StaffRole.onboarding_team_lead)
    case_id = tab(lead.get("/api/queue").json(), "team_overview")[0]
    held = frozenset({"queue.view_own", "task.reassign"})
    res = client_for(LEAD, StaffRole.onboarding_team_lead, permissions=held).post(
        f"/api/cases/{case_id}/assign", json={"ownerId": "stf-sam"}
    )
    assert res.status_code == 404


async def test_function_queues_hold_only_cases_ready_for_them(source: MockCaseSource) -> None:
    credit = await _queue(source, StaffRole.credit_specialist)
    assert credit.tabs[0].case_ids == ["c04", "c15", "c16"]
    stages = {c.id: c.stage.key for c in credit.cases if c.stage}
    assert stages == {"c04": "in_process", "c15": "new", "c16": "follow_up"}
    assert credit.declined_recently == 1  # Oakmont Pharmacy, 12 days ago

    gpo = await _queue(source, StaffRole.gpo_specialist)
    assert gpo.tabs[0].case_ids == ["c02", "c17", "c18"]

    mdm = await _queue(source, StaffRole.mdm_specialist)
    assert mdm.tabs[0].case_ids == ["c02", "c06", "c19"]


async def test_specialist_sees_own_live_cases_and_their_next_action(source: MockCaseSource) -> None:
    queue = await _queue(source, StaffRole.onboarding_specialist, SPECIALIST)
    assert queue.me.id == "stf-sam"
    assert queue.tabs[0].case_ids == ["c01", "c05", "c02", "c04", "c08", "c06", "c07", "c03"]
    assert queue.tabs[1].case_ids == ["a01", "a02"]
    nxt = {c.id: c.next_action.label for c in queue.cases}
    assert nxt["c03"] == "Retry invitation"
    assert nxt["c07"] == "Re-invite customer"
    assert nxt["c05"] == "Follow up with customer"
    assert nxt["c02"] == "Reconcile answers"
    assert nxt["c08"] == "Respond to Credit"
    assert nxt["c01"] == "Collect missing documents"
    assert nxt["c04"] == "Follow up with Credit"
    assert "c11" not in nxt, "another specialist's case is not sent"
    # With a team permission the case is there, as someone else's.
    held = ROLES["onboarding.specialist"] | {"queue.view_team"}
    team = await _queue(source, StaffRole.onboarding_specialist, SPECIALIST, held)
    others = next(c for c in team.cases if c.id == "c11")
    assert (others.owner_is_me, others.next_action.owner_label) == (False, "Avery Chen")


async def test_team_lead_next_actions_and_assignees(source: MockCaseSource) -> None:
    queue = await _queue(source, StaffRole.onboarding_team_lead)
    nxt = {c.id: c.next_action.label for c in queue.cases}
    assert nxt["c13"] == "Reassign to a specialist"
    assert nxt["c16"] == "Check in with owner"
    assert nxt["c02"] == "Escalate item"
    assert all(c.actions == ["assign_owner"] for c in queue.cases)
    assert {a.id for a in queue.assignees} == {"stf-sam", "stf-avery", "stf-luis", "stf-dana"}
    assert [i.id for i in queue.incoming] == ["i01", "i02", "i03"]


async def test_sales_sees_only_their_accounts(source: MockCaseSource) -> None:
    me = await source.identify(role=StaffRole.bd_sales_ae, email=SALES)
    assert me.id == "stf-max"
    queue = await _queue(source, StaffRole.bd_sales_ae, SALES)
    assert queue.tabs[0].case_ids == ["c12", "c14"]
    pending = [c.id for c in tab_cases(QueueTab.pending, await source.cases(EVERYTHING), me)]
    assert "c11" not in pending  # Alex Moreno's account
    by_id = {c.id: c for c in queue.cases}
    assert by_id["c14"].actions == ["release"]
    # Enrichment differences are shown to Sales but do not stop the release (WF v2.1).
    assert by_id["c12"].actions == ["release"]
    assert by_id["c12"].release_issue_count == 2
    assert by_id["a02"].outcome == "declined"


async def test_waiting_on_customer_or_mckesson(source: MockCaseSource) -> None:
    queue = await _queue(source, StaffRole.onboarding_specialist, SPECIALIST)
    by_id = {c.id: c for c in queue.cases}
    assert by_id["c05"].waiting_on.party == "customer"
    assert (by_id["c04"].waiting_on.party, by_id["c04"].waiting_on.label) == ("mckesson", "Credit")


# ── API ───────────────────────────────────────────────────────────────────────────────────────


def test_queue_defaults_to_the_primary_role() -> None:
    res = client_for(SPECIALIST, StaffRole.onboarding_specialist).get("/api/queue")
    assert res.status_code == 200
    body = res.json()
    assert body["role"] == "onboarding.specialist"
    assert body["me"] == {"id": "stf-sam", "name": "Sam Specialist", "openCases": None}
    first = case(body, "c01")
    assert first["nextAction"] == {
        "label": "Collect missing documents",
        "ownerLabel": "You",
        "mine": True,
    }
    assert first["goLiveDate"].count("-") == 2


def test_a_two_role_user_can_open_either_queue() -> None:
    client = client_for(DUAL, StaffRole.onboarding_team_lead, StaffRole.onboarding_specialist)
    assert client.get("/api/queue").json()["role"] == "onboarding.team_lead"
    lead = client.get("/api/queue", params={"role": "onboarding.team_lead"})
    assert lead.status_code == 200
    assert lead.json()["me"]["id"] == "stf-dana"


def test_a_role_the_user_does_not_hold_is_refused() -> None:
    res = client_for(SPECIALIST, StaffRole.onboarding_specialist).get(
        "/api/queue", params={"role": "credit.specialist"}
    )
    assert (res.status_code, res.json()["detail"]) == (403, "role_not_permitted")


def test_admin_has_no_queue() -> None:
    res = client_for("admin@mckesson.example", StaffRole.admin).get("/api/queue")
    assert (res.status_code, res.json()["detail"]) == (403, "no_queue_role")


def test_no_role_is_refused_before_any_queue() -> None:
    """No role, no permission: the interceptor refuses.

    A person who lost their role mid-session sees the 1.7 screen."""
    assert client_for("pending.role@mckesson.example").get("/api/queue").status_code == 403


def test_team_lead_assigns_an_owner() -> None:
    client = client_for(LEAD, StaffRole.onboarding_team_lead)
    url = "/api/cases/c13/assign"
    res = client.post(url, json={"ownerId": "stf-avery"})
    assert res.status_code == 200
    assert res.json() == {"caseId": "c13", "ownerId": "stf-avery"}
    after = case(client.get("/api/queue").json(), "c13")
    assert after["owner"]["name"] == "Avery Chen"
    assert after["reassigned"] is False

    bad = client.post(url, json={"ownerId": "stf-max"})  # not a specialist
    assert (bad.status_code, bad.json()["detail"]) == (409, "unknown_assignee")


def test_only_a_team_lead_may_assign() -> None:
    """A specialist lacks task.reassign (refused by the interceptor); the administrator holds it
    but is not a Team Lead (refused by the role rule)."""
    res = client_for(SPECIALIST, StaffRole.onboarding_specialist).post(
        "/api/cases/c13/assign", json={"ownerId": "stf-sam"}
    )
    assert res.status_code == 403
    admin = client_for("admin@mckesson.example", StaffRole.admin).post(
        "/api/cases/c13/assign", json={"ownerId": "stf-sam"}
    )
    assert (admin.status_code, admin.json()["detail"]) == (403, "no_queue_role")


def test_sales_releases_a_reviewed_case() -> None:
    client = client_for(SALES, StaffRole.bd_sales_ae)
    started = client.post("/api/cases/c01/release")  # already in progress
    assert (started.status_code, started.json()["detail"]) == (409, "not_allowed_now")
    released = client.post("/api/cases/c12/release")
    assert released.status_code == 200
    assert released.json() == {"caseId": "c12", "ownerId": None}
    queue = client.get("/api/queue").json()
    assert "c12" not in tab(queue, "start_onboarding")
    assert "c12" in tab(queue, "pending")
    # Released, the case is In Progress at once: there is nothing left to "start" (WF v2).
    assert case(queue, "c12")["status"] == "in_progress"


async def test_releasing_a_case_invites_the_customer(source: MockCaseSource) -> None:
    """Starting onboarding sends the invitation (the mock records it; it sends no email)."""
    released = await source.release("c12", actor_id="stf-max")
    assert released.access.invitation is InvitationState.sent
    assert released.access.invited_days_ago == 0


async def test_a_released_case_waits_on_the_customer_not_on_the_assignment(
    source: MockCaseSource,
) -> None:
    """WF v2.1: nothing waits for the Team Lead to assign an owner. Once released, the case waits
    for the customer to activate the invitation, before and after an owner is assigned."""
    await source.release("c12", actor_id="stf-max")
    released = next(c for c in await source.cases(EVERYTHING) if c.id == "c12")
    assert released.owner_id is None

    def row():  # c12 as its rep sees it
        return _queue(source, StaffRole.bd_sales_ae, email=SALES)

    mine = next(c for c in (await row()).cases if c.id == "c12")
    assert (mine.waiting_on.party, mine.waiting_on.label) == ("customer", "Customer")
    assert mine.next_action.label == "Waiting on Customer"
    lead = await _queue(source, StaffRole.onboarding_team_lead, email=LEAD)
    assert next(c for c in lead.cases if c.id == "c12").next_action.label == "Assign an owner"
    await source.assign_owner("c12", "stf-sam", actor_id="stf-lee")
    mine = next(c for c in (await row()).cases if c.id == "c12")
    assert mine.waiting_on.label == "Customer"


def test_mdm_work_arrives_assigned_and_has_no_pick_up() -> None:
    """The workflow gives MDM work to the designated MDM person (WF v2): it is theirs already."""
    client = client_for(MDM, StaffRole.mdm_specialist)
    row = case(client.get("/api/queue").json(), "c06")
    assert row["stage"]["key"] == "in_progress"
    assert row["nextAction"] == {"label": "Complete setup", "ownerLabel": "You", "mine": True}
    assert row["actions"] == []
    assert client.post("/api/cases/c06/pickup").status_code in (404, 405)


async def test_the_mdm_queue_holds_only_the_callers_own_work(source: MockCaseSource) -> None:
    """Another MDM person does not see work the workflow assigned to someone else."""
    other = StaffRecord(
        id="stf-other-mdm",
        name="Other MDM",
        email="other.mdm@mckesson.example",
        roles=(StaffRole.mdm_specialist,),
    )
    assert tab_cases(QueueTab.mdm_queue, await source.cases(EVERYTHING), other) == []


def test_sales_cannot_act_on_another_reps_case() -> None:
    # c11 belongs to Alex Moreno: for Max it does not exist.
    res = client_for(SALES, StaffRole.bd_sales_ae).post("/api/cases/c11/release")
    assert res.status_code == 404


def test_every_queue_route_declares_a_permission_the_matrix_knows() -> None:
    """Deny by default: each route names a code, and every role with a queue holds the code that
    opens it (Sales included, since migration ROLE_0002). Releasing needs its own code, held in
    the matrix by the role that takes the action (migration CCD_0002). MDM has no action code:
    the workflow assigns its work."""
    codes = {
        code
        for route in queue_routes.router.routes
        for code in declaration_of(route.endpoint).codes  # type: ignore[union-attr]
    }
    assert codes == {
        queue_routes.VIEW_QUEUE,
        queue_routes.REASSIGN,
        queue_routes.RELEASE,
    }
    assert queue_routes.RELEASE in ROLES[StaffRole.bd_sales_ae.value]
    assert "case.pickup_handoff" not in ROLES[StaffRole.mdm_specialist.value]
    for role in QUEUE_STAFF_ROLES:
        assert queue_routes.VIEW_QUEUE in ROLES[role.value], role
    assert queue_routes.REASSIGN in ROLES[StaffRole.onboarding_team_lead.value]


def test_the_real_app_serves_the_queue_routes() -> None:
    paths = {entry.path for entry in _entries(real_app.routes)}
    assert {"/api/queue", "/api/notifications", "/api/cases/{case_id}/release"} <= paths


def test_notifications_need_a_held_queue_role() -> None:
    lead = client_for(LEAD, StaffRole.onboarding_team_lead)
    res = lead.get("/api/notifications", params={"role": "credit.specialist"})
    assert (res.status_code, res.json()["detail"]) == (403, "role_not_permitted")
    admin = client_for("admin@mckesson.example", StaffRole.admin)
    assert admin.get("/api/notifications").status_code == 403


def test_oversized_notification_ids_are_refused() -> None:
    res = client_for(LEAD, StaffRole.onboarding_team_lead).post(
        "/api/notifications/read", json={"ids": ["x" * 500]}
    )
    assert res.status_code == 422


async def test_an_unknown_user_acts_as_the_roles_persona(source: MockCaseSource) -> None:
    me = await source.identify(role=StaffRole.gpo_specialist, email="real.person@mckesson.com")
    assert me.id == "stf-gia"


def test_read_store_forgets_the_oldest_reads_first() -> None:
    from app.cases.notifications import NotificationReadStore

    store = NotificationReadStore()
    store.MAX_PER_USER = 3
    store.mark_read("u", ["z", "a"])
    store.mark_read("u", ["m", "b"])
    assert store.read_ids("u") == {"a", "m", "b"}
    assert store.read_ids("other") == set()


def test_unknown_case_is_404() -> None:
    res = client_for(SALES, StaffRole.bd_sales_ae).post("/api/cases/nope/release")
    assert res.status_code == 404


def test_notifications_and_marking_them_read() -> None:
    client = client_for(LEAD, StaffRole.onboarding_team_lead)
    body = client.get("/api/notifications").json()
    reassigned = next(n for n in body["items"] if n["caseId"] == "c13")
    assert reassigned["text"].startswith("Brown Family Medicine was reassigned to you")
    assert reassigned["actionLabel"] == "Reassign to a specialist"
    assert body["unread"] == len(body["items"]) <= 8

    res = client.post("/api/notifications/read", json={"ids": [reassigned["id"]]})
    assert res.status_code == 204
    after = client.get("/api/notifications").json()
    assert after["unread"] == body["unread"] - 1
    assert next(n for n in after["items"] if n["id"] == reassigned["id"])["read"] is True


def test_team_lead_who_is_also_specialist_defaults_to_the_team_lead_role() -> None:
    """The order of StaffRole is a priority: with both roles the Team Lead one comes first, so it is
    the default of a call that names no role."""
    both = client_for(LEAD, StaffRole.onboarding_specialist, StaffRole.onboarding_team_lead)
    body = both.get("/api/queue").json()
    assert body["role"] == StaffRole.onboarding_team_lead.value


def test_notifications_are_those_of_all_the_callers_roles_and_need_no_role() -> None:
    """A person with two roles gets both roles' notifications in one list, with no role in the
    request; a role named in the query is checked but changes nothing."""
    both = client_for(LEAD, StaffRole.onboarding_team_lead, StaffRole.credit_specialist)
    body = both.get("/api/notifications").json()
    ids = {n["id"] for n in body["items"]}
    assert any(i.startswith("onboarding.team_lead:") for i in ids)
    assert any(i.startswith("credit.specialist:") for i in ids)
    assert len(body["items"]) <= 8 and body["unread"] == len(body["items"])
    # Newest first, as with one role.
    stamps = [n["createdAt"] for n in body["items"]]
    assert stamps == sorted(stamps, reverse=True)
    # A held role named in the query changes nothing; one not held is still refused.
    named = both.get("/api/notifications", params={"role": "credit.specialist"}).json()
    assert [(n["id"], n["text"]) for n in named["items"]] == [
        (n["id"], n["text"]) for n in body["items"]
    ]
    assert both.get("/api/notifications", params={"role": "gpo.specialist"}).status_code == 403


def test_a_case_waiting_on_onboarding_is_not_announced_as_ready() -> None:
    """Credit's follow-up (c16) and GPO's request for information (c02) wait on Onboarding, and a
    submitted enrollment (c17) is not "ready for enrollment" either."""
    credit = client_for(CREDIT, StaffRole.credit_specialist).get("/api/notifications").json()
    texts = {n["caseId"]: n["text"] for n in credit["items"]}
    assert texts["c04"].endswith("is ready for a credit decision.")
    assert "ready for a credit decision" not in texts.get("c16", "")
    gpo = client_for(GPO, StaffRole.gpo_specialist).get("/api/notifications").json()
    texts = {n["caseId"]: n["text"] for n in gpo["items"]}
    assert texts["c18"].endswith("is ready for GPO enrollment.")
    assert "ready for GPO enrollment" not in texts.get("c02", "")
    assert "ready for GPO enrollment" not in texts.get("c17", "")


def test_credit_sla_is_paused_while_credit_waits_on_onboarding() -> None:
    """WF v2.1: Credit's SLA clock stops while it waits for more information (c16)."""
    queue = client_for(CREDIT, StaffRole.credit_specialist).get("/api/queue").json()
    assert case(queue, "c16")["slaPaused"] is True
    assert case(queue, "c16")["health"] == "on_track"  # not late for Credit while paused
    assert case(queue, "c04")["slaPaused"] is False
    # The pause is Credit's: the specialist's view of the same case keeps the clock running.
    lead = client_for(LEAD, StaffRole.onboarding_team_lead).get("/api/queue").json()
    assert case(lead, "c16")["slaPaused"] is False
    assert case(lead, "c16")["health"] == "at_risk"


# ── configuration ─────────────────────────────────────────────────────────────────────────────


def test_mock_cases_are_refused_outside_local_dev(monkeypatch: pytest.MonkeyPatch) -> None:
    from app.cases import load_case_source

    monkeypatch.setenv("ENVIRONMENT", "production")
    monkeypatch.setenv("CASE_SOURCE", "mock")
    with pytest.raises(ConfigError):
        load_case_source()


@pytest.mark.parametrize("environment", ["local", "development", "dev", "DEV"])
def test_mock_cases_are_the_default_in_local_and_dev(
    monkeypatch: pytest.MonkeyPatch, environment: str
) -> None:
    from app.cases import load_case_source

    monkeypatch.setenv("ENVIRONMENT", environment)
    monkeypatch.delenv("CASE_SOURCE", raising=False)
    assert load_case_source() is not None
    reset_case_source()
    monkeypatch.setenv("CASE_SOURCE", "mock")
    assert load_case_source() is not None


@pytest.mark.parametrize("environment", ["", "qa", "production"])
def test_no_mock_cases_anywhere_else(monkeypatch: pytest.MonkeyPatch, environment: str) -> None:
    from app.cases import load_case_source

    monkeypatch.setenv("ENVIRONMENT", environment)
    monkeypatch.delenv("CASE_SOURCE", raising=False)
    assert load_case_source() is None


def test_assigning_a_case_that_closed_meanwhile_is_refused_by_the_source() -> None:
    """The source re-checks inside its lock: a case that stopped being live after the route
    looked at it is refused, not changed."""
    import asyncio

    from app.cases.source import CaseActionRefusedError

    source = MockCaseSource(today=TODAY)
    closed = next(c for c in source._cases if c.status.value == "ready_for_review")
    with pytest.raises(CaseActionRefusedError, match="not_live"):
        asyncio.run(source.assign_owner(closed.id, "stf-sam", actor_id="stf-lee"))
    assert closed.owner_id != "stf-sam" or closed.owner_id is None


@pytest.mark.parametrize(
    ("environment", "flag", "expected"),
    [
        ("local", None, 200),
        ("dev", None, 403),  # a real person in deployed dev is not given a made-up colleague
        ("dev", "true", 200),
        ("local", "false", 403),
    ],
)
def test_someone_not_in_the_mock_gets_a_persona_only_where_allowed(
    monkeypatch: pytest.MonkeyPatch, environment: str, flag: str | None, expected: int
) -> None:
    monkeypatch.setenv("ENVIRONMENT", environment)
    if flag is None:
        monkeypatch.delenv("CASE_MOCK_PERSONAS", raising=False)
    else:
        monkeypatch.setenv("CASE_MOCK_PERSONAS", flag)
    res = client_for("not.in.fixture@mckesson.example", StaffRole.gpo_specialist).get("/api/queue")
    assert res.status_code == expected
    if expected == 403:
        assert res.json()["detail"] == "no_staff_record"


def test_unknown_case_source_stops_the_start_up(monkeypatch: pytest.MonkeyPatch) -> None:
    from app.cases import load_case_source

    monkeypatch.setenv("CASE_SOURCE", "salesforce")
    with pytest.raises(ConfigError):
        load_case_source()


def test_no_case_source_outside_dev_is_503(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ENVIRONMENT", "production")
    res = client_for(SPECIALIST, StaffRole.onboarding_specialist).get("/api/queue")
    assert res.status_code == 503


async def test_an_action_is_not_offered_without_its_permission_code(
    source: MockCaseSource,
) -> None:
    """Sales with the queue but not `case.release`: the case is listed, "Start onboarding" is not
    offered, and the route refuses."""
    only_queue = frozenset({"queue.view_own"})
    queue = await _queue(source, StaffRole.bd_sales_ae, SALES, only_queue)
    assert queue.cases and all(c.actions == [] for c in queue.cases)
    res = client_for(SALES, StaffRole.bd_sales_ae, permissions=only_queue).post(
        "/api/cases/c14/release"
    )
    assert res.status_code == 403


def test_acting_as_a_persona_is_logged_with_the_real_user_id(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Ids only: who is acting, and as which fixture person. Never the email."""
    monkeypatch.setenv("ENVIRONMENT", "local")
    monkeypatch.delenv("CASE_MOCK_PERSONAS", raising=False)
    email = "not.in.fixture@mckesson.example"
    with capture_logs() as logs:
        res = client_for(email, StaffRole.gpo_specialist).get("/api/queue")
    assert res.status_code == 200
    used = [entry for entry in logs if entry["event"] == "staff_persona_used"]
    assert len(used) == 1
    assert used[0]["user_id"] and used[0]["staff_id"] and used[0]["role"] == "gpo.specialist"
    assert email not in str(used[0])

    with capture_logs() as logs:
        client_for(SALES, StaffRole.bd_sales_ae).get("/api/queue")
    assert not [entry for entry in logs if entry["event"] == "staff_persona_used"]


# ── tenancy (ADR-0008) ────────────────────────────────────────────────────────────────────────


@pytest.mark.parametrize("tenants", [(), (SES,)])
def test_staff_outside_the_cases_tenant_see_none_of_them(tenants: tuple[TenantInfo, ...]) -> None:
    """The mock cases belong to Provider Solutions. A Team Lead with no tenant, or in another
    one, holds the role and every permission and still sees nothing: no cases, no incoming
    practices, nobody to assign to."""
    lead = client_for(LEAD, StaffRole.onboarding_team_lead, tenants=tenants)
    queue = lead.get("/api/queue").json()
    assert queue["cases"] == [] and queue["incoming"] == [] and queue["assignees"] == []
    assert all(t["caseIds"] == [] for t in queue["tabs"])
    assert lead.get("/api/notifications").json()["items"] == []


def test_a_case_in_another_tenant_cannot_be_changed() -> None:
    """For someone outside its tenant the case does not exist: 404, and nothing changes."""
    in_ps = client_for(LEAD, StaffRole.onboarding_team_lead)
    case_id = tab(in_ps.get("/api/queue").json(), "team_overview")[0]
    owner_before = case(in_ps.get("/api/queue").json(), case_id)["owner"]
    in_ses = client_for(LEAD, StaffRole.onboarding_team_lead, tenants=(SES,))
    res = in_ses.post(f"/api/cases/{case_id}/assign", json={"ownerId": "stf-sam"})
    assert res.status_code == 404
    assert (
        client_for(SALES, StaffRole.bd_sales_ae, tenants=(SES,))
        .post("/api/cases/c14/release")
        .status_code
        == 404
    )
    assert case(in_ps.get("/api/queue").json(), case_id)["owner"] == owner_before


def test_a_member_of_the_super_tenant_sees_every_tenants_cases() -> None:
    in_ps = client_for(LEAD, StaffRole.onboarding_team_lead).get("/api/queue").json()
    in_super = client_for(LEAD, StaffRole.onboarding_team_lead, tenants=(MCKESSON,))
    assert {c["id"] for c in in_super.get("/api/queue").json()["cases"]} == {
        c["id"] for c in in_ps["cases"]
    }


async def test_a_case_cannot_be_assigned_to_someone_in_another_tenant(
    source: MockCaseSource,
) -> None:
    """A case is worked inside the tenant that owns it, even when the caller sees both."""
    sam = next(s for s in await source.staff() if s.id == "stf-sam")
    source._by_id["stf-sam"] = dataclasses.replace(sam, tenant_uid=SES_TENANT_UID)
    live = next(
        c for c in await source.cases(EVERYTHING) if c.owner_id != "stf-sam" and c.archived is None
    )
    with pytest.raises(CaseActionRefusedError) as refused:
        await source.assign_owner(live.id, "stf-sam", actor_id="stf-lee")
    assert refused.value.reason == "unknown_assignee"


def test_the_mock_sign_in_staff_work_in_provider_solutions() -> None:
    """Without a tenant the local mock staff would see an empty dashboard."""
    from app.deps import MOCK_STAFF_TENANT

    assert MOCK_STAFF_TENANT.uid == PROVIDER_SOLUTIONS_TENANT_UID


def test_the_server_says_who_each_case_may_be_assigned_to() -> None:
    """The assign drawer shows what the server allows: the specialists of the case's tenant, on
    cases the caller may assign, and nobody on a queue that cannot assign."""
    queue = client_for(LEAD, StaffRole.onboarding_team_lead).get("/api/queue").json()
    everyone = {a["id"] for a in queue["assignees"]}
    assignable = [c for c in queue["cases"] if "assign_owner" in c["actions"]]
    assert assignable and all(set(c["assigneeIds"]) == everyone for c in assignable)
    assert all(c["assigneeIds"] == [] for c in queue["cases"] if "assign_owner" not in c["actions"])
    mine = client_for(SPECIALIST, StaffRole.onboarding_specialist).get("/api/queue").json()
    assert all(c["assigneeIds"] == [] for c in mine["cases"])


async def test_a_specialist_in_another_tenant_is_not_offered_for_the_case(
    source: MockCaseSource,
) -> None:
    lee = await source.identify(role=StaffRole.onboarding_team_lead, email=LEAD)
    staff = [
        dataclasses.replace(s, tenant_uid=SES_TENANT_UID) if s.id == "stf-sam" else s
        for s in await source.staff()
    ]
    queue = build_queue(
        role=StaffRole.onboarding_team_lead,
        me=lee,
        staff=staff,
        cases=await source.cases(EVERYTHING),
        incoming=await source.incoming(),
        last_synced_at=await source.last_synced_at(),
        permissions=ROLES[StaffRole.onboarding_team_lead.value],
    )
    offered = {i for c in queue.cases for i in c.assignee_ids}
    assert offered and "stf-sam" not in offered


async def test_release_checks_the_actor_again_inside_the_source(
    source: MockCaseSource,
) -> None:
    """The route has checked the caller; the source repeats it with the change."""
    with pytest.raises(CaseActionRefusedError) as not_rep:
        await source.release("c12", actor_id="stf-sam")  # not this case's sales rep
    assert not_rep.value.reason == "not_your_case"


def test_seeing_every_tenant_is_not_permission_to_act() -> None:
    """A member of the super tenant sees every tenant's cases; what they may do still comes from
    their permissions."""
    held = frozenset({"queue.view_own", "queue.view_team"})
    lead = client_for(LEAD, StaffRole.onboarding_team_lead, permissions=held, tenants=(MCKESSON,))
    queue = lead.get("/api/queue").json()
    assert queue["cases"] and all(c["actions"] == [] for c in queue["cases"])
    case_id = queue["cases"][0]["id"]
    res = lead.post(f"/api/cases/{case_id}/assign", json={"ownerId": "stf-sam"})
    assert res.status_code == 403


# ── the task-driven queue ─────────────────────────────────────────────────────────────────────


async def test_a_task_lists_a_case_in_the_credit_queue(source: MockCaseSource) -> None:
    """The database holds no Credit flags: an open task for the role puts the case in the Credit
    queue, with "Respond to a task" as its next action."""
    cases = await source.cases(EVERYTHING)
    me = await source.identify(role=StaffRole.credit_specialist, email="someone@example.test")
    flagged = {c.id for c in tab_cases(QueueTab.credit_queue, cases, me)}
    extra = next(c for c in cases if c.id not in flagged and not is_closed(c))
    queue = build_queue(
        role=StaffRole.credit_specialist,
        me=me,
        staff=await source.staff(),
        cases=cases,
        incoming=await source.incoming(),
        last_synced_at=await source.last_synced_at(),
        permissions=ROLES["credit.specialist"],
        task_cases={extra.id},
    )
    assert extra.id in queue.tabs[0].case_ids
    row = next(c for c in queue.cases if c.id == extra.id)
    assert row.next_action.label == "Respond to a task"


def test_the_queue_keeps_every_case_when_the_source_has_no_task_rules() -> None:
    """The mock has no task rules (`visible_case_ids` is None): every case of the caller's tenants
    stays, so the dashboard still works on the mock source."""
    queue = client_for(LEAD, StaffRole.onboarding_team_lead).get("/api/queue").json()
    assert queue["cases"], "the mock gives the Team Lead cases"


def test_the_queue_lists_only_the_cases_the_runner_allows(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def only_c06(self: MockCaseSource, case_id: str | None = None) -> frozenset[str]:
        return frozenset({"c06"})

    monkeypatch.setattr(MockCaseSource, "visible_case_ids", only_c06)
    queue = client_for(LEAD, StaffRole.onboarding_team_lead).get("/api/queue").json()
    assert {c["id"] for c in queue["cases"]} <= {"c06"}


def test_an_empty_answer_from_the_runner_is_no_case_never_every_case(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def nothing(self: MockCaseSource, case_id: str | None = None) -> frozenset[str]:
        return frozenset()

    monkeypatch.setattr(MockCaseSource, "visible_case_ids", nothing)
    queue = client_for(LEAD, StaffRole.onboarding_team_lead).get("/api/queue").json()
    assert queue["cases"] == []


# ---------------------------------------------------- the owner pool by the assigner's tenant
def test_a_mckesson_lead_may_assign_a_mckesson_specialist_but_a_ps_lead_may_not() -> None:
    from mckesson_db.access import TenantScope
    from mckesson_db.constants import PROVIDER_SOLUTIONS_TENANT_UID, SUPER_TENANT_UID

    person = StaffRecord(
        id="stf-mck-spec",
        name="McKesson Specialist",
        email="mck.spec@mckesson.example",
        roles=(StaffRole.onboarding_specialist,),
        tenant_uid=SUPER_TENANT_UID,
    )
    mckesson_lead = TenantScope(everything=True, tenant_uids=frozenset())
    ps_lead = TenantScope(everything=False, tenant_uids=frozenset({PROVIDER_SOLUTIONS_TENANT_UID}))
    assert person.assignable_in(PROVIDER_SOLUTIONS_TENANT_UID, mckesson_lead)
    assert not person.assignable_in(PROVIDER_SOLUTIONS_TENANT_UID, ps_lead)
    assert not person.assignable_in(PROVIDER_SOLUTIONS_TENANT_UID)


def test_the_role_a_person_chose_is_kept_by_the_server_and_needs_no_role_in_a_request() -> None:
    both = client_for(LEAD, StaffRole.onboarding_specialist, StaffRole.onboarding_team_lead)
    # No choice yet: the highest-priority role.
    assert both.get("/api/queue").json()["role"] == "onboarding.team_lead"
    chosen = both.put("/api/me/view", json={"role": "onboarding.specialist"})
    assert (chosen.status_code, chosen.json()) == (200, {"role": "onboarding.specialist"})
    # Every call after it follows the choice with no role sent.
    assert both.get("/api/queue").json()["role"] == "onboarding.specialist"
    # A role named in the request still wins for that one call.
    assert both.get("/api/queue", params={"role": "onboarding.team_lead"}).json()["role"] == (
        "onboarding.team_lead"
    )
    both.put("/api/me/view", json={"role": "onboarding.team_lead"})
    assert both.get("/api/queue").json()["role"] == "onboarding.team_lead"


def test_a_role_the_person_does_not_hold_cannot_be_chosen() -> None:
    one = client_for(SPECIALIST, StaffRole.onboarding_specialist)
    res = one.put("/api/me/view", json={"role": "onboarding.team_lead"})
    assert (res.status_code, res.json()["detail"]) == (403, "role_not_permitted")
    assert one.put("/api/me/view", json={"role": "not.a.role"}).status_code == 422
    assert one.get("/api/queue").json()["role"] == "onboarding.specialist"
