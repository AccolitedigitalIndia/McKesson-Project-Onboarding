"""Case Details "Tasks": which tasks each role sees, and answering them as the workflow engine does.

Author: Mehzabeen Malik
"""

from __future__ import annotations

import asyncio
import dataclasses

import pytest
from app.cases import get_case_source
from app.cases.mock_source import MockCaseSource
from app.cases.mock_tasks import ENGINE_TASKS
from app.cases.records import CaseRecord, TaskRecord
from app.cases.source import CaseActionRefusedError, CaseNotFoundError, CaseSource
from app.cases.tasks import (
    ANSWER_PERMISSIONS,
    can_answer,
    common_function,
    open_task_count,
    visible_tasks,
    visible_to,
)
from app.routes.workflow import ACT_PERMISSIONS
from mckesson_db.constants import SES_TENANT_UID
from shared_api import CaseOutcome, StaffRole
from testing.scope import EVERYTHING
from testing.staff_client import (
    CREDIT,
    DUAL,
    LEAD,
    MCKESSON,
    MDM,
    SALES,
    SES,
    SPECIALIST,
    TODAY,
    client_for,
)

pytestmark = pytest.mark.usefixtures("fresh_cases")

S, L = StaffRole.onboarding_specialist, StaffRole.onboarding_team_lead
SALES_ROLE, CREDIT_ROLE = StaffRole.bd_sales_ae, StaffRole.credit_specialist
MDM_ROLE = StaffRole.mdm_specialist


@pytest.fixture
def source() -> MockCaseSource:
    return MockCaseSource(today=TODAY)


def _tasks(email: str, role: StaffRole, case_id: str) -> dict:
    res = client_for(email, role).get(f"/api/cases/{case_id}/tasks", params={"role": role.value})
    assert res.status_code == 200, res.text
    return res.json()


def _answer(email: str, role: StaffRole, case_id: str, task_id: str, **body: object):
    return client_for(email, role).post(
        f"/api/cases/{case_id}/tasks/{task_id}/answer", params={"role": role.value}, json=body
    )


def _case(case_id: str) -> CaseRecord:
    return next(c for c in asyncio.run(get_case_source().cases(EVERYTHING)) if c.id == case_id)


def await_tasks(source: CaseSource, case_id: str) -> list[TaskRecord]:
    """The source's tasks, from a test that is not async (the route tests use a sync client)."""
    return list(asyncio.run(source.tasks(case_id)))


def _ids(tasks: list[dict]) -> list[str]:
    return [t["id"] for t in tasks]


# ── the engine's definitions ──────────────────────────────────────────────────────────────────


def test_answering_needs_what_the_runner_asks_for_on_an_approve() -> None:
    assert set(ANSWER_PERMISSIONS) == set(ACT_PERMISSIONS)


def test_engine_tasks_copy_the_release_definitions() -> None:
    review = ENGINE_TASKS["S01-30"]
    assert review.role == "bd.sales_ae"  # sales.account_manager in the release, renamed
    assert [a.status for a in review.answers] == ["release", "rerun", "cancel"]
    assert review.answers[0].event == "command_center.case.released"
    assert review.answers[2].requires_note and review.answers[2].reason == "terminated_by_person"
    assign = ENGINE_TASKS["S02-9"]
    assert assign.role == "onboarding.team_lead"
    assert assign.answers[0].ask_owner and assign.answers[0].owner_role == "onboarding.specialist"
    assert ENGINE_TASKS["S02-10"].role == "mdm.specialist"
    # Only steps 1 and 2 are here.
    assert {t.step for t in ENGINE_TASKS.values()} == {"S01", "S02"}


# ── who sees which ────────────────────────────────────────────────────────────────────────────


async def test_the_specialist_sees_every_teams_tasks(source: MockCaseSource) -> None:
    tasks = visible_tasks(await source.tasks("c01"), S)
    # Sales' review (done), the Team Lead's assignment (done) and MDM's shell account (open).
    assert {"bd.sales_ae", "onboarding.team_lead", "mdm.specialist"} <= {t.role for t in tasks}


async def test_function_roles_see_their_own_functions_tasks(source: MockCaseSource) -> None:
    mdm = visible_tasks(await source.tasks("c01"), MDM_ROLE)
    assert [t.key for t in mdm] == ["S02-10"]
    assert visible_tasks(await source.tasks("c01"), CREDIT_ROLE) == []


async def test_a_person_with_two_roles_sees_what_either_role_sees(
    source: MockCaseSource,
) -> None:
    tasks = await source.tasks("c01")
    both = visible_to(tasks, (MDM_ROLE, CREDIT_ROLE))
    assert {t.id for t in both} == {t.id for t in visible_tasks(tasks, MDM_ROLE)}
    assert {t.id for t in visible_to(tasks, (CREDIT_ROLE, S))} == {
        t.id for t in visible_tasks(tasks, S)
    }
    assert visible_to(tasks, (CREDIT_ROLE,)) == []


def test_the_team_label_names_a_function_only_when_all_the_roles_share_it() -> None:
    assert common_function((MDM_ROLE,)) is not None
    assert common_function((MDM_ROLE, CREDIT_ROLE)) is None
    assert common_function((MDM_ROLE, L)) is None
    assert common_function((S, L)) is None


async def test_a_task_can_be_answered_by_any_role_the_person_holds(
    source: MockCaseSource,
) -> None:
    task = next(t for t in await source.tasks("c01") if t.role == MDM_ROLE.value and t.answers)
    held = (CREDIT_ROLE, MDM_ROLE)
    task = dataclasses.replace(task, status="open")
    assert can_answer(task, held, locked=False, permissions=ANSWER_PERMISSIONS)
    assert not can_answer(task, (CREDIT_ROLE,), locked=False, permissions=ANSWER_PERMISSIONS)


async def test_sales_sees_only_its_own_engine_tasks(source: MockCaseSource) -> None:
    tasks = visible_tasks(await source.tasks("c12"), SALES_ROLE)
    assert [t.id for t in tasks] == ["c12-S01-30"]
    assert open_task_count(await source.tasks("c12"), (SALES_ROLE,)) == 1


def test_the_case_detail_counts_the_open_tasks() -> None:
    body = client_for(SPECIALIST, S).get("/api/cases/c05", params={"role": S.value}).json()
    assert body["openTasks"] == len(_tasks(SPECIALIST, S, "c05")["open"])


# ── step 1: Sales review ──────────────────────────────────────────────────────────────────────


def test_sales_releases_the_case_by_answering_the_review() -> None:
    task = _tasks(SALES, SALES_ROLE, "c12")["open"][0]
    assert task["step"] == "Step 1"
    assert [a["status"] for a in task["answers"]] == ["release", "rerun", "cancel"]
    res = _answer(SALES, SALES_ROLE, "c12", task["id"], answer="release")
    assert res.status_code == 200, res.text
    assert res.json()["status"] == "done"
    case = client_for(SALES, SALES_ROLE).get("/api/cases/c12").json()["case"]
    assert case["status"] == "in_progress"
    # The release raises step 2: the Team Lead now has the owner to assign.
    lead = _tasks(LEAD, L, "c12")["open"]
    assert "c12-S02-9" in _ids(lead)


def test_running_the_lookups_again_raises_a_new_review() -> None:
    res = _answer(SALES, SALES_ROLE, "c12", "c12-S01-30", answer="rerun")
    assert res.status_code == 200
    body = _tasks(SALES, SALES_ROLE, "c12")
    assert _ids(body["open"]) == ["c12-S01-30-2"]
    assert _ids(body["completed"]) == ["c12-S01-30"]


def test_cancelling_needs_a_reason_and_closes_the_case() -> None:
    res = _answer(SALES, SALES_ROLE, "c12", "c12-S01-30", answer="cancel")
    assert res.status_code == 422 and res.json()["detail"] == "note_required"
    res = _answer(SALES, SALES_ROLE, "c12", "c12-S01-30", answer="cancel", note="Duplicate")
    assert res.status_code == 200
    assert _case("c12").archived is CaseOutcome.cancelled
    # A closed case is no longer Sales' to start: it leaves the dashboard, with its page.
    queue = _queue(SALES, SALES_ROLE)
    assert all("c12" not in t["caseIds"] for t in queue["tabs"])
    assert client_for(SALES, SALES_ROLE).get("/api/cases/c12").status_code == 404


def test_start_onboarding_is_offered_only_while_the_review_is_open() -> None:
    """c14 has a mandatory field to fill in before its review: a release would be refused, so
    the page does not offer it. c12 waits at its review."""
    sales = client_for(SALES, SALES_ROLE)
    assert sales.get("/api/cases/c14").json()["case"]["actions"] == []
    assert sales.get("/api/cases/c12").json()["case"]["actions"] == ["release"]


def test_a_release_does_not_move_the_day_the_case_was_created() -> None:
    sales = client_for(SALES, SALES_ROLE)
    before = sales.get("/api/cases/c12").json()["dates"]["createdOn"]
    assert sales.post("/api/cases/c12/release").status_code == 200
    assert sales.get("/api/cases/c12").json()["dates"]["createdOn"] == before


def test_an_unknown_answer_is_refused() -> None:
    res = _answer(SALES, SALES_ROLE, "c12", "c12-S01-30", answer="approve")
    assert res.status_code == 422 and res.json()["detail"] == "unknown_answer"


async def test_mandatory_fields_then_a_failed_lookup_then_review() -> None:
    # c14: a mandatory field is missing, and the NPI lookup will fail.
    assert _ids(_tasks(SALES, SALES_ROLE, "c14")["open"]) == ["c14-S01-11"]
    res = _answer(SALES, SALES_ROLE, "c14", "c14-S01-11", answer="corrected", values={})
    assert res.status_code == 422 and res.json()["detail"] == "answer_needs_value"
    values = {
        k: "x"
        for k in ("legal_name", "address", "primary_contact_email", "specialty", "location_count")
    }
    res = _answer(SALES, SALES_ROLE, "c14", "c14-S01-11", answer="corrected", values=values)
    assert res.status_code == 200
    # The failed lookup goes to the Team Lead; Sales waits. The Team Lead cannot open a case
    # before its release in the Command Center yet (see the cases README), so the source is
    # answered directly here.
    assert _tasks(SALES, SALES_ROLE, "c14")["open"] == []
    source = get_case_source()
    lookup = next(t for t in await source.tasks("c14") if t.id == "c14-S01-22")
    assert lookup.role == "onboarding.team_lead" and lookup.status == "open"
    await source.answer_task("c14", lookup.id, answer="retry", actor_id="stf-lee")
    assert _ids(_tasks(SALES, SALES_ROLE, "c14")["open"]) == ["c14-S01-30"]


async def test_answering_one_failed_lookup_leaves_the_other_one_open(
    source: MockCaseSource,
) -> None:
    """Two lookups failed: retrying (or ignoring) the first clears only that one. The second
    gets its own task, and the Sales review waits for it."""
    source._facts["c14"] = {"lexisnexis_failed", "npi_failed"}
    first = next(t for t in await source.tasks("c14") if t.status == "open")
    assert first.key == "S01-20"
    await source.answer_task("c14", first.id, answer="retry", actor_id="stf-lee")
    assert source._facts["c14"] == {"npi_failed"}
    assert [t.key for t in await source.tasks("c14") if t.status == "open"] == ["S01-22"]
    await source.answer_task("c14", "c14-S01-22", answer="ignore", actor_id="stf-lee")
    assert [t.key for t in await source.tasks("c14") if t.status == "open"] == ["S01-30"]


def test_a_task_of_another_role_cannot_be_answered() -> None:
    res = _answer(LEAD, L, "c13", "c13-S02-8", answer="resend")
    assert res.status_code == 403


def test_answering_twice_is_a_conflict() -> None:
    assert _answer(SALES, SALES_ROLE, "c12", "c12-S01-30", answer="rerun").status_code == 200
    res = _answer(SALES, SALES_ROLE, "c12", "c12-S01-30", answer="rerun")
    # The done task is still visible, and no longer open: reload, not "you may not".
    assert res.status_code == 409 and res.json()["detail"] == "task_not_open"


def test_start_onboarding_on_the_dashboard_answers_the_review_task() -> None:
    res = client_for(SALES, SALES_ROLE).post("/api/cases/c12/release")
    assert res.status_code == 200, res.text
    source = get_case_source()
    assert source._answered["c12"] == {"S01-30": 1}  # type: ignore[attr-defined]
    review = next(t for t in await_tasks(source, "c12") if t.key == "S01-30")
    assert review.status == "done" and review.completed_by == "Max Manager"
    assert review.outcome == ENGINE_TASKS["S01-30"].answers[0].label


def test_a_case_is_released_only_through_its_open_review() -> None:
    """The release is the review's answer: a case with something before the review (c14: a
    missing mandatory field), or one cancelled at the review, cannot be released."""
    sales = client_for(SALES, SALES_ROLE)
    res = sales.post("/api/cases/c14/release")
    assert res.status_code == 409 and res.json()["detail"] == "review_not_open"
    assert _answer(SALES, SALES_ROLE, "c12", "c12-S01-30", answer="cancel", note="Duplicate")
    assert sales.post("/api/cases/c12/release").status_code in (403, 404, 409)
    source = get_case_source()
    by_id = {c.id: c for c in asyncio.run(source.cases(EVERYTHING))}
    assert by_id["c14"].status.value == "ready_for_review"
    assert by_id["c12"].archived is CaseOutcome.cancelled
    assert by_id["c12"].access.invitation.value == "not_sent"


def test_the_review_stays_on_record_after_the_release() -> None:
    sales = client_for(SALES, SALES_ROLE)
    sales.post("/api/cases/c12/release-review/issues/r1", json={"action": "override", "note": "ok"})
    assert sales.post("/api/cases/c12/release").status_code == 200
    review = asyncio.run(get_case_source().case_extras("c12")).release
    assert review is not None and review.issues[0].settled == "overridden"
    # The page no longer shows it.
    assert sales.get("/api/cases/c12").json().get("releaseReview") is None


def test_what_sales_wrote_about_a_setting_is_not_in_the_cases_history() -> None:
    sales = client_for(SALES, SALES_ROLE)
    body = {"value": "Not required", "reason": "Customer left the GPO"}
    assert sales.post("/api/cases/c12/release-review/config/gpo", json=body).status_code == 200
    extras = asyncio.run(get_case_source().case_extras("c12"))
    assert all("Customer left the GPO" not in a.text for a in extras.activity)
    assert next(k for k in extras.release.config if k.key == "gpo").reason == body["reason"]


def test_a_value_longer_than_the_limit_is_refused() -> None:
    res = _answer(
        SALES, SALES_ROLE, "c14", "c14-S01-11", answer="corrected", values={"legal_name": "x" * 501}
    )
    assert res.status_code == 422


# ── step 2: the owner, the invitation, the shell account ─────────────────────────────────────


def test_a_person_with_two_roles_gets_the_tasks_of_both_whatever_role_is_named() -> None:
    dual = client_for(DUAL, S, L)
    body = dual.get("/api/cases/c13/tasks").json()
    assert _ids(body["open"]) == _ids(_tasks(LEAD, L, "c13")["open"])
    # The role named in the query is not used: the other role gives the same page.
    other = dual.get("/api/cases/c13/tasks", params={"role": S.value})
    assert other.status_code == 200 and other.json() == body


def test_a_person_with_two_roles_answers_a_task_of_one_without_naming_a_role() -> None:
    dual = client_for(DUAL, S, L)
    res = dual.post(
        "/api/cases/c13/tasks/c13-S02-9/answer", json={"answer": "assign", "ownerId": "stf-avery"}
    )
    assert res.status_code == 200, res.text


def test_a_closed_case_is_read_only_in_every_role_of_a_person() -> None:
    body = client_for(SPECIALIST, S, L).get("/api/cases/a01/tasks").json()
    assert body["readOnly"] is True
    assert all(not t["canAnswer"] for t in body["open"] + body["completed"])


def test_a_task_of_a_role_the_person_does_not_hold_is_not_answerable() -> None:
    # c13 has no owner: a specialist does not see it, and naming the lead role in the request
    # does not change that (the role in the query is not used).
    specialist = client_for(SPECIALIST, S)
    _tasks(SPECIALIST, S, "c05")  # positive control: a case the specialist owns opens
    shown = specialist.get("/api/cases/c13/tasks", params={"role": L.value})
    assert shown.status_code == 404
    res = specialist.post(
        "/api/cases/c13/tasks/c13-S02-9/answer",
        params={"role": L.value},
        json={"answer": "assign", "ownerId": "stf-avery"},
    )
    assert res.status_code == 404


def test_the_detail_badge_counts_the_tasks_of_all_the_roles_of_the_person() -> None:
    dual = client_for(DUAL, S, L)
    open_tasks = dual.get("/api/cases/c13/tasks").json()["open"]
    assert open_tasks  # the lead's assignment task
    for params in ({}, {"role": L.value}):
        detail = dual.get("/api/cases/c13", params=params)
        assert detail.status_code == 200, detail.text
        assert detail.json()["openTasks"] == len(open_tasks)


# c20 is owned by the person below (the specialist role opens it) and has an open task of the MDM
# role, which the MDM role opens it through: both roles see the case.
def test_two_roles_that_both_see_the_case_give_one_page_whatever_role_is_named() -> None:
    both = client_for(DUAL, S, MDM_ROLE)
    body = both.get("/api/cases/c20/tasks").json()
    assert "c20-S02-10" in _ids(body["open"])
    assert body["function"] is None  # the roles do not share a team
    for role in (S, MDM_ROLE):
        named = both.get("/api/cases/c20/tasks", params={"role": role.value})
        assert named.status_code == 200 and named.json() == body


def test_the_second_role_lets_the_person_answer_the_task_of_that_role() -> None:
    both = client_for(DUAL, S, MDM_ROLE)
    task = next(
        t for t in both.get("/api/cases/c20/tasks").json()["open"] if t["id"] == "c20-S02-10"
    )
    assert task["canAnswer"] is True
    only_specialist = client_for(DUAL, S)
    task = next(
        t
        for t in only_specialist.get("/api/cases/c20/tasks").json()["open"]
        if t["id"] == "c20-S02-10"
    )
    assert task["canAnswer"] is False  # an onboarding role sees it, but it is the MDM role's task
    refused = only_specialist.post(
        "/api/cases/c20/tasks/c20-S02-10/answer", json={"answer": "created"}
    )
    assert refused.status_code == 403
    done = both.post("/api/cases/c20/tasks/c20-S02-10/answer", json={"answer": "created"})
    assert done.status_code == 200, done.text


def test_the_detail_badge_of_a_person_with_two_roles_matches_the_tasks_tab() -> None:
    both = client_for(DUAL, S, MDM_ROLE)
    open_tasks = both.get("/api/cases/c20/tasks").json()["open"]
    for params in ({}, {"role": S.value}, {"role": MDM_ROLE.value}):
        detail = both.get("/api/cases/c20", params=params)
        assert detail.status_code == 200, detail.text
        assert detail.json()["openTasks"] == len(open_tasks)


def test_a_case_is_locked_only_when_it_is_read_only_in_every_role_of_the_person(
    source: MockCaseSource,
) -> None:
    from app.routes.cases import _locked, _Opened

    def opened(case_id: str, *roles: StaffRole) -> _Opened:
        case = source._find(case_id)
        me = source._by_id["stf-lee"]  # the team lead: owns none of these cases
        return _Opened(role=roles[0], me=me, case=case, cases=[case], roles=roles)

    # c05 is owned by someone else: read-only for a specialist, not for a lead.
    assert _locked(opened("c05", S)) is True
    assert _locked(opened("c05", L)) is False
    assert _locked(opened("c05", S, L)) is False
    assert _locked(opened("c05", L, S)) is False
    # a closed case is read-only in every role.
    assert _locked(opened("a01", S, L)) is True


def test_the_team_lead_assigns_the_owner_by_answering() -> None:
    task = next(t for t in _tasks(LEAD, L, "c13")["open"] if t["id"] == "c13-S02-9")
    assert task["answers"][0]["askOwner"] is True
    res = _answer(LEAD, L, "c13", "c13-S02-9", answer="assign")
    assert res.status_code == 422 and res.json()["detail"] == "owner_required"
    res = _answer(LEAD, L, "c13", "c13-S02-9", answer="assign", ownerId="stf-lee")
    assert res.status_code == 422 and res.json()["detail"] == "owner_not_allowed"
    res = _answer(LEAD, L, "c13", "c13-S02-9", answer="assign", ownerId="stf-avery")
    assert res.status_code == 200
    case = client_for(LEAD, L).get("/api/cases/c13").json()["case"]
    assert case["owner"]["id"] == "stf-avery"


def test_assigning_by_answering_needs_the_assign_code() -> None:
    """The dashboard's "Assign owner" needs `task.reassign`; so does the task that does the same."""
    held = frozenset({"queue.view_own", "queue.view_team", "document.review"})
    lead = client_for(LEAD, L, permissions=held)
    body = lead.get("/api/cases/c13/tasks", params={"role": L.value}).json()
    task = next(t for t in body["open"] if t["id"] == "c13-S02-9")
    assert task["canAnswer"] is False and task["answers"] == []
    res = lead.post(
        "/api/cases/c13/tasks/c13-S02-9/answer",
        params={"role": L.value},
        json={"answer": "assign", "ownerId": "stf-avery"},
    )
    assert res.status_code == 403


def test_the_specialist_resends_a_failed_invitation(source: MockCaseSource) -> None:
    open_ = _ids(_tasks(SPECIALIST, S, "c03")["open"])
    assert "c03-S02-6" in open_
    res = _answer(SPECIALIST, S, "c03", "c03-S02-6", answer="retry")
    assert res.status_code == 200
    assert "c03-S02-6" not in _ids(_tasks(SPECIALIST, S, "c03")["open"])


async def test_mdm_creates_the_shell_account(source: MockCaseSource) -> None:
    open_ = [t for t in await source.tasks("c01") if t.id == "c01-S02-10"]
    assert open_ and open_[0].status == "open"
    done = await source.answer_task("c01", "c01-S02-10", answer="created", actor_id="stf-mo")
    assert done.status == "done" and done.completed_by == "Mo MDM"
    assert not [t for t in await source.tasks("c01") if t.status == "open" and "S02-10" in t.id]


# ── a case reached through a task (the workflow runner's visibility) ─────────────────────────


def test_the_team_lead_opens_a_case_before_its_release_to_answer_a_failed_lookup() -> None:
    """c14 waits for Sales' review, so it is in none of the Team Lead's tabs. Its NPI lookup
    failed, and that task is the Team Lead's: the case opens for them, and the answer raises the
    review for Sales."""
    sales = client_for(SALES, SALES_ROLE)
    values = {
        k: "x"
        for k in ("legal_name", "address", "primary_contact_email", "specialty", "location_count")
    }
    assert _answer(SALES, SALES_ROLE, "c14", "c14-S01-11", answer="corrected", values=values)
    lead = client_for(LEAD, L)
    detail = lead.get("/api/cases/c14", params={"role": L.value})
    assert detail.status_code == 200 and detail.json()["case"]["status"] == "ready_for_review"
    # The task is the next step, on its own: the case's other items (it has no owner yet) are
    # listed, and none of them is marked as the next step in its place.
    body = detail.json()
    assert body["nextStep"] == {"title": "Respond to a task", "text": None, "hasTask": True}
    assert body["attention"] and not any(a["next"] for a in body["attention"])
    assert _ids(_tasks(LEAD, L, "c14")["open"]) == ["c14-S01-22"]
    assert _answer(LEAD, L, "c14", "c14-S01-22", answer="retry").status_code == 200
    # Still theirs to read once answered (it once had their task), and Sales has the review.
    assert lead.get("/api/cases/c14", params={"role": L.value}).status_code == 200
    assert _ids(_tasks(SALES, SALES_ROLE, "c14")["open"]) == ["c14-S01-30"]
    assert sales.get("/api/cases/c14").status_code == 200


def _queue(email: str, role: StaffRole, **kwargs: object) -> dict:
    res = client_for(email, role, **kwargs).get("/api/queue", params={"role": role.value})
    assert res.status_code == 200, res.text
    return res.json()


def _row(queue: dict, case_id: str) -> dict:
    return next(c for c in queue["cases"] if c["id"] == case_id)


def _tab(queue: dict, tab_id: str) -> list[str]:
    return next(t["caseIds"] for t in queue["tabs"] if t["id"] == tab_id)


def test_the_team_leads_dashboard_lists_a_case_with_a_failed_lookup_until_it_is_answered() -> None:
    """A case before its release is not the Team Lead's to see, until it has a task for them."""
    assert "c14" not in _tab(_queue(LEAD, L), "team_overview")
    values = {
        k: "x"
        for k in ("legal_name", "address", "primary_contact_email", "specialty", "location_count")
    }
    assert _answer(SALES, SALES_ROLE, "c14", "c14-S01-11", answer="corrected", values=values)
    queue = _queue(LEAD, L)
    assert "c14" in _tab(queue, "team_overview")
    row = _row(queue, "c14")
    assert row["status"] == "ready_for_review" and row["actions"] == []
    assert row["nextAction"] == {"label": "Respond to a task", "ownerLabel": "You", "mine": True}
    # Answered: nothing of the Team Lead's is open on it, so it leaves their dashboard.
    assert _answer(LEAD, L, "c14", "c14-S01-22", answer="retry").status_code == 200
    assert "c14" not in _tab(_queue(LEAD, L), "team_overview")
    # A case that waits for Sales with nothing for the Team Lead is never listed.
    assert "c12" not in _tab(_queue(LEAD, L), "team_overview")


def test_mdms_dashboard_lists_a_case_with_the_shell_account_to_create() -> None:
    queue = _queue(MDM, MDM_ROLE)
    assert "c01" in _tab(queue, "mdm_queue")
    assert _row(queue, "c01")["nextAction"]["label"] == "Respond to a task"
    # A case handed to MDM keeps its own next action.
    assert _row(queue, "c06")["nextAction"]["label"] != "Respond to a task"
    assert _answer(MDM, MDM_ROLE, "c01", "c01-S02-10", answer="created").status_code == 200
    assert "c01" not in _tab(_queue(MDM, MDM_ROLE), "mdm_queue")


def test_a_case_with_a_task_is_listed_only_inside_the_callers_tenants() -> None:
    assert _queue(MDM, MDM_ROLE, tenants=(SES,))["cases"] == []
    assert _queue(MDM, MDM_ROLE, tenants=())["cases"] == []


def test_a_specialist_and_sales_get_no_case_from_a_task() -> None:
    """Their dashboards list their own cases only, whatever tasks their role has elsewhere."""
    specialist = _queue(SPECIALIST, S)
    assert all(
        c["owner"] and c["owner"]["id"] == "stf-sam"
        for c in specialist["cases"]
        if c["id"] in _tab(specialist, "my_queue")
    )
    assert "c13" not in _tab(specialist, "my_queue")  # no owner, with Specialist tasks on it


def test_the_team_lead_does_not_open_a_case_before_release_that_has_no_task_for_them() -> None:
    # c12 waits for Sales' review and nothing failed: no task of the Team Lead's, so no case.
    res = client_for(LEAD, L).get("/api/cases/c12", params={"role": L.value})
    assert res.status_code == 404


def test_mdm_opens_a_case_to_create_the_shell_account_before_it_is_handed_to_mdm() -> None:
    mdm = client_for(MDM, MDM_ROLE)
    assert mdm.get("/api/cases/c01", params={"role": MDM_ROLE.value}).status_code == 200
    # The page says what there is to do, as the dashboard does, and points at the Tasks page.
    detail = mdm.get("/api/cases/c01", params={"role": MDM_ROLE.value}).json()
    assert detail["nextStep"] == {"title": "Respond to a task", "text": None, "hasTask": True}
    assert detail["case"]["nextAction"]["mine"] is True
    body = _tasks(MDM, MDM_ROLE, "c01")
    assert _ids(body["open"]) == ["c01-S02-10"] and body["open"][0]["canAnswer"] is True
    assert _answer(MDM, MDM_ROLE, "c01", "c01-S02-10", answer="created").status_code == 200
    # Answered: nothing is left for MDM on this case.
    after = mdm.get("/api/cases/c01", params={"role": MDM_ROLE.value}).json()
    assert after["nextStep"] is None
    # A case handed to MDM keeps its own next step, which is not a task.
    handed = mdm.get("/api/cases/c06", params={"role": MDM_ROLE.value}).json()
    assert handed["nextStep"]["hasTask"] is False
    assert _ids(_tasks(MDM, MDM_ROLE, "c01")["completed"]) == ["c01-S02-10"]


def test_a_task_opens_a_case_only_for_the_team_lead_and_the_function_roles() -> None:
    """An Onboarding Specialist sees the cases they own and Sales their own: a task for the role
    on someone else's case does not open it. Credit has no task on c01."""
    # c14 waits for Sales' review: its tasks are Sales' and the Team Lead's, none a Specialist's.
    specialist = client_for(SPECIALIST, S)
    assert specialist.get("/api/cases/c14", params={"role": S.value}).status_code == 404
    credit = client_for(CREDIT, CREDIT_ROLE)
    assert credit.get("/api/cases/c01", params={"role": CREDIT_ROLE.value}).status_code == 404


@pytest.mark.parametrize("tenants", [(), (SES,)])
def test_a_task_does_not_open_a_case_of_another_tenant(tenants: tuple) -> None:
    mdm = client_for(MDM, MDM_ROLE, tenants=tenants)
    assert mdm.get("/api/cases/c01", params={"role": MDM_ROLE.value}).status_code == 404
    res = mdm.post(
        "/api/cases/c01/tasks/c01-S02-10/answer",
        params={"role": MDM_ROLE.value},
        json={"answer": "created"},
    )
    assert res.status_code == 404


# ── read-only ─────────────────────────────────────────────────────────────────────────────────


def test_read_only_cases_offer_no_task_actions() -> None:
    body = _tasks(MDM, MDM_ROLE, "c19")
    assert body["readOnly"] is False  # MDM works c19
    closed = _tasks(SPECIALIST, S, "a01")
    assert closed["readOnly"] is True
    assert all(not t["canAnswer"] for t in closed["open"] + closed["completed"])


# ── tenancy (ADR-0008) ────────────────────────────────────────────────────────────────────────


def test_a_member_of_the_super_tenant_sees_the_tasks() -> None:
    body = client_for(LEAD, L, tenants=(MCKESSON,)).get("/api/cases/c05/tasks").json()
    assert _ids(body["open"]) == _ids(_tasks(LEAD, L, "c05")["open"])


@pytest.mark.parametrize("tenants", [(), (SES,)])
def test_tasks_of_a_case_in_another_tenant_do_not_exist(tenants: tuple) -> None:
    """The mock cases belong to Provider Solutions. Someone with no tenant, or in another one,
    holds the role and every permission and still gets a 404 on each task route, and nothing
    changes."""
    lead = client_for(LEAD, L, tenants=tenants)
    role = {"role": L.value}
    assert lead.get("/api/cases/c13/tasks", params=role).status_code == 404
    res = lead.post(
        "/api/cases/c13/tasks/c13-S02-9/answer",
        params=role,
        json={"answer": "assign", "ownerId": "stf-avery"},
    )
    assert res.status_code == 404
    sales = client_for(SALES, SALES_ROLE, tenants=tenants)
    res = sales.post(
        "/api/cases/c12/tasks/c12-S01-30/answer",
        params={"role": SALES_ROLE.value},
        json={"answer": "release"},
    )
    assert res.status_code == 404
    # Unchanged, as their own tenant sees them.
    assert "c12-S01-30" in _ids(_tasks(SALES, SALES_ROLE, "c12")["open"])
    assert "c13-S02-9" in _ids(_tasks(LEAD, L, "c13")["open"])


async def test_a_case_cannot_go_to_someone_in_another_tenant(source: MockCaseSource) -> None:
    """A case is worked inside the tenant that owns it, even when the caller sees both."""
    avery = source._by_id["stf-avery"]
    source._by_id["stf-avery"] = dataclasses.replace(avery, tenant_uid=SES_TENANT_UID)
    with pytest.raises(CaseActionRefusedError) as refused:
        await source.answer_task(
            "c13", "c13-S02-9", answer="assign", actor_id="stf-lee", owner_id="stf-avery"
        )
    assert refused.value.reason == "owner_not_allowed"
    assert next(c for c in await source.cases(EVERYTHING) if c.id == "c13").owner_id is None


def test_a_specialist_in_another_tenant_is_not_offered_as_owner() -> None:
    source = get_case_source()
    source._staff = [  # type: ignore[attr-defined]
        dataclasses.replace(s, tenant_uid=SES_TENANT_UID) if s.id == "stf-avery" else s
        for s in source._staff  # type: ignore[attr-defined]
    ]
    offered = {a["id"] for a in _tasks(LEAD, L, "c13")["assignees"]}
    assert offered and "stf-avery" not in offered


# ── the state is checked again with the change ────────────────────────────────────────────────


async def test_the_source_refuses_an_answer_to_a_closed_task(source: MockCaseSource) -> None:
    await source.answer_task("c01", "c01-S02-10", answer="created", actor_id="stf-mo")
    with pytest.raises(CaseActionRefusedError, match="task_not_open"):
        await source.answer_task("c01", "c01-S02-10", answer="created", actor_id="stf-mo")


async def test_the_source_refuses_a_task_of_a_case_that_closed(source: MockCaseSource) -> None:
    """The route looked at an open case; it was cancelled before the change was made. A closed
    case raises no task (the engine cancels them), so there is nothing left to answer."""
    source._find("c01").archived = CaseOutcome.cancelled
    with pytest.raises(CaseNotFoundError):
        await source.answer_task("c01", "c01-S02-10", answer="created", actor_id="stf-mo")
    assert not [t for t in await source.tasks("c01") if t.status == "open"]


def test_the_lock_out_task_carries_its_open_question() -> None:
    assert "72 hours is also open" in (ENGINE_TASKS["S02-8"].open_question or "")
    assert "or the team lead). Who" in (ENGINE_TASKS["S02-8"].open_question or "")
