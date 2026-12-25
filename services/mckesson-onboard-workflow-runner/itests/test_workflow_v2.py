"""Workflow v2.3 (tab Flow v2.3 of
docs/public/3.Workflow_Engine/0.Step_By_Step_Playback_For_All_Teams.html):
Steps 1 to 4 of release 1.

Step 1 (ON SVOC): the entities, the mandatory fields, the three lookups, the HIN the system asks
for itself, and the Sales review that is always raised (release, run the lookups again, cancel).
Step 2 (Invitation): the invitation, its 48 and 72 hour clocks, a failed call, a bounce, the
sign-in. At the release a team lead assigns the case and the system sends the shell account request.

Seeds from ``itests/db`` and ``itests/db/v2`` (the only workflow), then runs everything in one
rolled-back transaction, with the controller, the executor and the simulated adapters, as
``test_s01_chain`` does. Time is moved by pulling the saved due times back.
"""

from __future__ import annotations

import uuid
from typing import Any

import httpx
import pytest
import pytest_asyncio
from sqlalchemy.ext.asyncio import AsyncConnection

from app.executor.base import PermanentFailure
from app.executor.senders.invite import InviteUserSender
from app.runtime.actions import default_factory as event_actions
from app.runtime.scheduled import deliver_due
from itests.helpers import (  # noqa: F401  (fixtures)
    EMAIL,
    build_client,
    client,
    db,
    evaluate,
    event,
    post,
    sessions,
    settle,
    start_event,
    step_status,
)
from testing.sql_files import SCRIPTS_DIR

V2 = SCRIPTS_DIR / "v2"
SALES_REVIEW = "Sales review of what was found"
REVIEW_TITLE = f"{SALES_REVIEW}: release the case, run the lookups again, or cancel it"
MANDATORY = "Mandatory fields are missing"
ASSIGN = "Assign the case"
SHELL_REQUEST = "salesforce.request_account_number"
OWNER = (
    "00000000-0000-0000-0002-000000000101"  # the test Onboarding Specialist (006_staff_users.sql)
)
TEAM_LEAD = "00000000-0000-0000-0002-000000000102"


SPECIALISTS = (
    "SELECT ug.user_uid FROM onboard.user_group ug JOIN onboard.auth_group g "
    "ON g.uid = ug.group_uid WHERE g.group_name = 'onboarding.specialist'"
)


@pytest_asyncio.fixture(autouse=True)
async def a_person_picks_the_owner(db: AsyncConnection) -> None:  # noqa: F811
    """The tests of this module walk the manual path of "Assign the case": nobody holds the
    Onboarding Specialist role, so the system picks no owner and the Team Lead gets the task.
    ``answer`` brings OWNER back when a test names him. (The automatic pick has its own tests in
    ``test_auto_assign_owner.py``.) Rolled back with the test."""
    await db.exec_driver_sql(
        f"UPDATE onboard.\"user\" SET status = 'disabled' WHERE uid IN ({SPECIALISTS})"
    )


async def bring_back_specialists(db: AsyncConnection) -> None:  # noqa: F811
    await db.exec_driver_sql(
        f"UPDATE onboard.\"user\" SET status = 'active' WHERE uid IN ({SPECIALISTS})"
    )


# ---------------------------------------------------------------- helpers
def v2_start(opportunity: str, *, without: tuple[str, ...] = ()) -> dict[str, Any]:
    """A start event with every mandatory field, less the ones named."""
    body = start_event(
        opportunity,
        identifiers={"npi": "1234567893"},
    )
    body["values"] = {
        **body["values"],
        "legal_name": "Patel Ophthalmology",
        "address": {"city": "Austin", "state": "TX"},
    }
    for key in without:
        del body["values"][key]
    return body


async def begin(client: httpx.AsyncClient, opportunity: str, **kw: Any) -> str:  # noqa: F811
    response = await post(client, v2_start(opportunity, **kw))
    assert response.status_code == 202, response.text
    return str(response.json()["onboarding_case_uid"])


async def rows(db: AsyncConnection, sql: str) -> list[tuple[Any, ...]]:  # noqa: F811
    return [tuple(r) for r in (await db.exec_driver_sql(sql)).all()]


async def open_tasks(db: AsyncConnection, case: str) -> dict[str, str]:  # noqa: F811
    """Title -> role of the tasks still open."""
    found = await rows(
        db,
        "SELECT title, for_role FROM runtime.task "
        f"WHERE onboarding_case_uid = '{case}' AND status IN ('open', 'in_progress')",
    )
    return {str(t): str(r) for t, r in found}


def titled(tasks: dict[str, str], start: str) -> list[str]:
    return [t for t in tasks if t.startswith(start)]


async def task_id(db: AsyncConnection, case: str, title_start: str) -> str:  # noqa: F811
    found = await rows(
        db,
        f"SELECT uid FROM runtime.task WHERE onboarding_case_uid = '{case}' "
        f"AND title LIKE '{title_start.replace(chr(39), chr(39) * 2)}%' "
        "AND status IN ('open', 'in_progress')",
    )
    assert len(found) == 1, (title_start, found)
    return str(found[0][0])


async def answer(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
    case: str,
    title_start: str,
    status: str,
    **body: Any,
) -> httpx.Response:
    task = await task_id(db, case, title_start)
    if body.get("owner_user_uid") == OWNER:
        await db.exec_driver_sql(
            f"UPDATE onboard.\"user\" SET status = 'active' WHERE uid = '{OWNER}'"
        )
    return await client.post(
        f"/tasks/{task}/approve", json={"actor": "a.shah", "answer": status, **body}
    )


async def case_status(db: AsyncConnection, case: str) -> str:  # noqa: F811
    return str(
        (await rows(db, f"SELECT status FROM runtime.onboarding_case WHERE uid = '{case}'"))[0][0]
    )


async def run_no(db: AsyncConnection, case: str, step: str) -> int:  # noqa: F811
    found = await rows(
        db,
        "SELECT i.run_no FROM runtime.workflow_step_instance i "
        "JOIN config.workflow_step s ON s.uid = i.workflow_step_uid "
        f"WHERE i.onboarding_case_uid = '{case}' AND s.code = '{step}'",
    )
    return int(found[0][0])


async def scheduled(db: AsyncConnection, case: str) -> list[tuple[str, str]]:  # noqa: F811
    found = await rows(
        db,
        "SELECT event_type, status FROM runtime.scheduled_event "
        f"WHERE onboarding_case_uid = '{case}' ORDER BY event_type, status",
    )
    return [(str(t), str(s)) for t, s in found]


async def outbox_calls(db: AsyncConnection, case: str) -> list[str]:  # noqa: F811
    found = await rows(
        db,
        "SELECT coalesce(payload->>'operation', action_type) FROM runtime.outbox_action "
        f"WHERE onboarding_case_uid = '{case}' ORDER BY created_at",
    )
    return [str(r[0]) for r in found]


async def value(db: AsyncConnection, case: str, field: str) -> Any:  # noqa: F811
    found = await rows(
        db,
        "SELECT v.value_text FROM runtime.onboarding_case_value v "
        "JOIN config.data_field f ON f.uid = v.data_field_uid "
        f"WHERE v.onboarding_case_uid = '{case}' AND f.field_key = '{field}' AND v.is_current",
    )
    return found[0][0] if found else None


async def pull_back(db: AsyncConnection, case: str, hours: int) -> None:  # noqa: F811
    """As if ``hours`` hours had passed: every event still to come is that much closer."""
    await db.exec_driver_sql(
        f"UPDATE runtime.scheduled_event SET due_at = due_at - interval '{hours} hours' "
        f"WHERE onboarding_case_uid = '{case}' AND status = 'scheduled'"
    )


async def age_events(db: AsyncConnection, case: str) -> None:  # noqa: F811
    """Everything received so far is a minute older. A restart forgets the events that came before
    it, and the whole test runs in one transaction, where now() is one instant for every row."""
    await db.exec_driver_sql(
        "UPDATE runtime.event_inbox SET received_at = received_at - interval '1 minute' "
        f"WHERE onboarding_case_uid = '{case}'"
    )


async def deliver(db: AsyncConnection, case: str) -> int:  # noqa: F811
    return await deliver_due(sessions(db), event_actions(), case_uid=uuid.UUID(case))


@pytest.fixture
def hibcc_has_a_hin(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("app.adapters.simulated.has_a_hin", lambda tenant_code: True)


@pytest.fixture
def hibcc_has_no_hin(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("app.adapters.simulated.has_a_hin", lambda tenant_code: False)


async def to_review(client: httpx.AsyncClient, db: AsyncConnection, opp: str) -> str:  # noqa: F811
    """A case whose lookups are done, waiting for Sales."""
    case = await begin(client, opp)
    await settle(db, case)
    assert titled(await open_tasks(db, case), SALES_REVIEW)
    return case


async def released(client: httpx.AsyncClient, db: AsyncConnection, opp: str) -> str:  # noqa: F811
    case = await to_review(client, db, opp)
    assert (await answer(client, db, case, SALES_REVIEW, "release")).status_code == 200
    await settle(db, case)
    return case


# ---- Step 1
async def test_a_start_runs_on_the_only_workflow(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
) -> None:
    case = await begin(client, "v21-start-1")
    await evaluate(db, case)
    assert await step_status(db, case) == {"S01": "started"}
    assert await rows(
        db,
        "SELECT w.workflow_key FROM runtime.onboarding_case c "
        "JOIN config.workflow_version v ON v.uid = c.workflow_version_uid "
        f"JOIN config.workflow w ON w.uid = v.workflow_uid WHERE c.uid = '{case}'",
    ) == [("onboarding_v2",)]


async def test_the_sales_review_is_always_raised_even_when_every_lookup_found_something(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
    hibcc_has_a_hin: None,
) -> None:
    case = await begin(client, "v21-review-1")
    await settle(db, case)
    # no score, no gate: the lookups are done, so the case goes to Sales
    assert await open_tasks(db, case) == {REVIEW_TITLE: "bd.sales_ae"}
    assert await step_status(db, case) == {"S01": "started"}
    assert (
        await rows(
            db,
            "SELECT 1 FROM runtime.onboarding_case_decision "
            f"WHERE onboarding_case_uid = '{case}' AND kind = 'augmentation'",
        )
        == []
    )
    calls = await outbox_calls(db, case)
    assert {"lexisnexis.lookup", "hibcc.lookup", "npi.lookup"} <= set(calls)
    assert "hibcc.request_hin" not in calls  # it had a HIN
    assert "augmentation.score" not in calls
    listed = (await client.get("/tasks", params={"onboarding_id": case})).json()
    assert [(t["role"], t["user_type"]) for t in listed] == [("bd.sales_ae", "internal")]


async def test_a_missing_mandatory_field_holds_the_lookups_until_sales_acts(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
) -> None:
    case = await begin(client, "v21-mand-1", without=("specialty",))
    await settle(db, case)
    assert titled(await open_tasks(db, case), MANDATORY)
    calls = await outbox_calls(db, case)
    assert not {"lexisnexis.lookup", "hibcc.lookup", "npi.lookup"} & set(calls)
    assert not titled(await open_tasks(db, case), SALES_REVIEW)


async def test_overriding_the_missing_fields_needs_a_reason_and_starts_the_lookups(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
) -> None:
    case = await begin(client, "v21-mand-2", without=("specialty",))
    await settle(db, case)
    refused = await answer(client, db, case, MANDATORY, "override")
    assert refused.status_code == 422 and refused.json()["error"]["code"] == "note_required"
    done = await answer(client, db, case, MANDATORY, "override", note="the customer has none")
    assert done.status_code == 200, done.text
    await settle(db, case)
    assert {"lexisnexis.lookup", "hibcc.lookup", "npi.lookup"} <= set(await outbox_calls(db, case))
    assert titled(await open_tasks(db, case), SALES_REVIEW)


async def test_correcting_the_missing_fields_records_them_and_starts_the_lookups(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
) -> None:
    case = await begin(client, "v21-mand-3", without=("specialty",))
    await settle(db, case)
    values = {
        "legal_name": "Patel Ophthalmology",
        "address": {"city": "Austin", "state": "TX"},
        "primary_contact_email": EMAIL,
        "specialty": "ophthalmology",
        "location_count": 3,
    }
    missing = await answer(client, db, case, MANDATORY, "corrected")
    assert missing.status_code == 422  # the answer asks for the fields
    done = await answer(client, db, case, MANDATORY, "corrected", values=values)
    assert done.status_code == 200, done.text
    await settle(db, case)
    assert await value(db, case, "specialty") == "ophthalmology"
    assert titled(await open_tasks(db, case), SALES_REVIEW)


async def test_without_a_hin_the_system_asks_hibcc_itself_with_no_task_and_no_timers(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
    hibcc_has_no_hin: None,
) -> None:
    case = await begin(client, "v21-hin-1")
    await settle(db, case)
    assert "hibcc.request_hin" in await outbox_calls(db, case)
    assert list(await open_tasks(db, case)) == [REVIEW_TITLE]
    assert await scheduled(db, case) == []
    # HIBCC answers later, as an event, and the HIN is recorded
    issued = event("hibcc.hin.issued", {"onboarding_id": case}, identifiers={"hin": "HIN-0001"})
    assert (await post(client, issued)).status_code == 202
    await settle(db, case)
    assert await rows(
        db,
        "SELECT id_value FROM runtime.tenant_id t JOIN runtime.onboarding_case c "
        f"ON c.tenant_uid = t.tenant_uid WHERE c.uid = '{case}' AND t.id_type = 'hin'",
    ) == [("HIN-0001",)]


async def test_running_the_lookups_again_restarts_step_1_and_raises_a_new_review(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
    hibcc_has_a_hin: None,
) -> None:
    case = await to_review(client, db, "v21-rerun-1")
    assert await run_no(db, case, "S01") == 1
    assert (await answer(client, db, case, SALES_REVIEW, "rerun")).status_code == 200
    await settle(db, case)
    assert await run_no(db, case, "S01") == 1  # the form is open: nothing restarted yet
    assert not titled(await open_tasks(db, case), SALES_REVIEW)
    assert titled(await open_tasks(db, case), CUSTOMER_FORM)
    values = {
        "legal_name": "Patel Ophthalmology",
        "address": {"city": "Austin", "state": "TX"},
        "primary_contact_email": EMAIL,
        "specialty": "ophthalmology",
        "location_count": 3,
    }
    form = await answer(client, db, case, CUSTOMER_FORM, "submit", values=values)
    assert form.status_code == 200, form.text
    await settle(db, case)
    assert await run_no(db, case, "S01") == 2
    assert await step_status(db, case) == {"S01": "started"}
    # the lookups were asked again, in the new run, and Sales has one open review again
    assert (await outbox_calls(db, case)).count("npi.lookup") == 2
    assert len(titled(await open_tasks(db, case), SALES_REVIEW)) == 1
    assert await rows(
        db,
        "SELECT count(*) FROM runtime.task WHERE title LIKE 'Sales review%' "
        f"AND onboarding_case_uid = '{case}'",
    ) == [(2,)]


async def test_leaving_the_customer_data_form_goes_back_to_the_review(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
    hibcc_has_a_hin: None,
) -> None:
    case = await to_review(client, db, "v24-leave-form-1")
    assert (await answer(client, db, case, SALES_REVIEW, "rerun")).status_code == 200
    await settle(db, case)
    assert titled(await open_tasks(db, case), CUSTOMER_FORM)
    assert (await answer(client, db, case, CUSTOMER_FORM, "leave")).status_code == 200
    await settle(db, case)
    tasks = await open_tasks(db, case)
    assert not titled(tasks, CUSTOMER_FORM)
    assert len(titled(tasks, SALES_REVIEW)) == 1


async def test_releasing_the_case_ends_step_1_and_starts_step_2(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
    hibcc_has_a_hin: None,
) -> None:
    case = await released(client, db, "v21-release-1")
    assert await step_status(db, case) == {"S01": "done", "S02": "started"}
    assert await rows(
        db,
        "SELECT kind || ':' || outcome FROM runtime.onboarding_case_decision "
        f"WHERE onboarding_case_uid = '{case}'",
    ) == [("launch:confirmed",)]


async def test_cancelling_from_the_review_ends_the_case_and_all_open_work(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
    hibcc_has_a_hin: None,
) -> None:
    case = await to_review(client, db, "v21-cancel-1")
    refused = await answer(client, db, case, SALES_REVIEW, "cancel")
    assert refused.status_code == 422  # a reason in words is required
    done = await answer(client, db, case, SALES_REVIEW, "cancel", note="customer withdrew")
    assert done.status_code == 200, done.text
    await settle(db, case)
    assert await case_status(db, case) == "cancelled"
    assert await open_tasks(db, case) == {}
    assert await rows(
        db,
        "SELECT to_status, note FROM runtime.onboarding_status_history "
        f"WHERE onboarding_case_uid = '{case}' AND to_status = 'cancelled'",
    ) == [("cancelled", "customer withdrew")]


async def test_cancelling_after_the_release_cancels_the_scheduled_events_and_open_tasks(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
    hibcc_has_a_hin: None,
) -> None:
    case = await released(client, db, "v21-cancel-2")
    assert {s for _, s in await scheduled(db, case)} == {"scheduled"}
    cancel = event(
        "command_center.onboarding.cancelled",
        {"onboarding_id": case},
        reason="terminated_by_person",
        data={"note": "no longer a customer"},
    )
    assert (await post(client, cancel)).status_code == 202
    await settle(db, case)
    assert await case_status(db, case) == "cancelled"
    assert await open_tasks(db, case) == {}
    assert {s for _, s in await scheduled(db, case)} == {"cancelled"}


async def test_a_cancelled_case_can_be_moved_to_the_trash_and_back_without_losing_anything(
    db: AsyncConnection,  # noqa: F811
    hibcc_has_a_hin: None,
) -> None:
    async with build_client(db, console_api_enabled=True) as screen:
        case = await released(screen, db, "v21-trash-1")

        async def listed(trashed: bool = False) -> list[str]:
            url = "/cases" + ("?trashed=true" if trashed else "")
            return [w["onboarding_id"] for w in (await screen.get(url)).json()]

        # a live case is not trashed: it must be cancelled first
        refused = await screen.post(f"/cases/{case}/trash")
        assert refused.status_code == 409
        assert case in await listed()
        cancel = event(
            "command_center.onboarding.cancelled",
            {"onboarding_id": case},
            reason="terminated_by_person",
            data={"note": "no longer a customer"},
        )
        assert (await post(screen, cancel)).status_code == 202
        await settle(db, case)
        before = await rows(
            db,
            "SELECT (SELECT count(*) FROM runtime.task WHERE onboarding_case_uid = c.uid), "
            "(SELECT count(*) FROM runtime.onboarding_status_history "
            f" WHERE onboarding_case_uid = c.uid) FROM runtime.onboarding_case c "
            f"WHERE c.uid = '{case}'",
        )

        assert (await screen.post(f"/cases/{case}/trash")).json() == {"trashed": True}
        assert case not in await listed()  # hidden from the dropdown
        shown = [w for w in (await screen.get("/cases?trashed=true")).json()]
        assert [w["trashed"] for w in shown if w["onboarding_id"] == case] == [True]
        detail = (await screen.get(f"/cases/{case}")).json()
        assert detail["status"] == "cancelled" and detail["trashed_at"] is not None
        # nothing was deleted
        assert (
            await rows(
                db,
                "SELECT (SELECT count(*) FROM runtime.task WHERE onboarding_case_uid = c.uid), "
                "(SELECT count(*) FROM runtime.onboarding_status_history "
                f" WHERE onboarding_case_uid = c.uid) FROM runtime.onboarding_case c "
                f"WHERE c.uid = '{case}'",
            )
            == before
        )

        assert (await screen.post(f"/cases/{case}/restore")).json() == {"trashed": False}
        assert case in await listed()
        assert (await screen.get(f"/cases/{case}")).json()["trashed_at"] is None
        missing = "00000000-0000-0000-0000-00000000dead"
        assert (await screen.post(f"/cases/{missing}/trash")).status_code == 404


async def test_the_owner_must_belong_to_the_tenant_that_works_the_case(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
    hibcc_has_a_hin: None,
) -> None:
    """OWNER holds the right role, in Provider Solutions. The case is worked by SES: not theirs."""
    case = await released(client, db, "v21-rel-4")
    await db.exec_driver_sql(
        "UPDATE runtime.onboarding_case SET owning_tenant_uid = "
        f"'00000000-0000-0000-0000-000000030000' WHERE uid = '{case}'"
    )
    refused = await answer(client, db, case, ASSIGN, "assign", owner_user_uid=OWNER)
    assert refused.status_code == 422, refused.text
    assert refused.json()["error"]["code"] == "owner_not_allowed"


# ---------------------------------------------------------------- at the release
async def test_at_the_release_the_team_lead_gets_a_task_and_the_shell_account_request_goes_out(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
    hibcc_has_a_hin: None,
) -> None:
    case = await released(client, db, "v21-rel-2")
    tasks = await open_tasks(db, case)
    assert (
        tasks["Assign the case: pick the Onboarding Specialist who owns it"]
        == "onboarding.team_lead"
    )
    # flow v2.3 (Q9): the system sends the shell account request; OnBoard makes no task for MDM
    assert not titled(tasks, "Create the shell account")
    assert not [t for t, role in tasks.items() if role == "mdm.specialist"]
    calls = await outbox_calls(db, case)
    assert "invite_user" in calls  # the invitation goes out with it
    assert calls.count(SHELL_REQUEST) == 1


async def test_assigning_the_case_sets_its_owner_and_only_an_internal_user_can_own_it(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
    hibcc_has_a_hin: None,
) -> None:
    case = await released(client, db, "v21-rel-3")
    assert await rows(
        db, f"SELECT owner_user_uid FROM runtime.onboarding_case WHERE uid = '{case}'"
    ) == [(None,)]
    needs_owner = await answer(client, db, case, ASSIGN, "assign")
    assert needs_owner.status_code == 422
    stranger = await answer(client, db, case, ASSIGN, "assign", owner_user_uid=str(uuid.uuid4()))
    assert stranger.status_code == 422
    assert stranger.json()["error"]["code"] == "owner_not_allowed"
    wrong_role = await answer(client, db, case, ASSIGN, "assign", owner_user_uid=TEAM_LEAD)
    assert wrong_role.status_code == 422  # the team lead does not hold the specialist role
    done = await answer(client, db, case, ASSIGN, "assign", owner_user_uid=OWNER)
    assert done.status_code == 200, done.text
    assert await rows(
        db, f"SELECT owner_user_uid FROM runtime.onboarding_case WHERE uid = '{case}'"
    ) == [(uuid.UUID(OWNER),)]


async def test_the_assign_task_names_the_role_and_the_staff_list_offers_its_users(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
    hibcc_has_a_hin: None,
) -> None:
    case = await released(client, db, "v21-rel-5")
    listed = (await client.get("/tasks", params={"onboarding_id": case})).json()
    (assign,) = [t for t in listed if t["title"].startswith(ASSIGN)]
    (option,) = assign["answer_options"]
    assert option["ask_owner"] is True and option["owner_role"] == "onboarding.specialist"
    await bring_back_specialists(db)
    staff = await client.get("/staff", params={"role": option["owner_role"]})
    assert staff.status_code == 200
    assert [s["user_id"] for s in staff.json()] == [OWNER]  # one test user for the role
    assert all("email" not in s for s in staff.json())
    assert (await client.get("/staff", params={"role": "no.such.role"})).json() == []


async def test_there_is_a_test_user_for_each_internal_role(
    db: AsyncConnection,  # noqa: F811
) -> None:
    await bring_back_specialists(db)
    roles = await rows(
        db,
        "SELECT g.group_name FROM onboard.auth_group g WHERE g.role_type = 'internal' "
        "AND g.is_active ORDER BY 1",
    )
    held = await rows(
        db,
        "SELECT g.group_name FROM onboard.user_group ug JOIN onboard.auth_group g "
        'ON g.uid = ug.group_uid JOIN onboard."user" u ON u.uid = ug.user_uid '
        "WHERE u.email LIKE 'dev.%@example.invalid' AND u.status = 'active' ORDER BY 1",
    )
    assert held == roles


async def test_the_shell_account_number_is_recorded_when_its_event_arrives(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
    hibcc_has_a_hin: None,
) -> None:
    case = await released(client, db, "v21-rel-4")
    # the request alone records nothing
    assert (await outbox_calls(db, case)).count(SHELL_REQUEST) == 1
    assert await value(db, case, "sap_account_number") is None
    number = event(
        "salesforce.account.number_returned",
        {"onboarding_id": case},
        values={"sap_account_number": "0001234567"},
    )
    assert (await post(client, number)).status_code == 202
    await settle(db, case)
    assert await value(db, case, "sap_account_number") == "0001234567"
    assert (await outbox_calls(db, case)).count(SHELL_REQUEST) == 1  # still sent once


# ---- Step 2
async def test_the_invitation_starts_the_48_and_72_hour_clocks(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
    hibcc_has_a_hin: None,
) -> None:
    case = await released(client, db, "v21-inv-1")
    assert await scheduled(db, case) == [
        ("workflow.timer.s02_lockout.due", "scheduled"),
        ("workflow.timer.s02_reminder.due", "scheduled"),
    ]
    due = await rows(
        db,
        "SELECT event_type, round(extract(epoch FROM due_at - created_at) / 3600) "
        f"FROM runtime.scheduled_event WHERE onboarding_case_uid = '{case}' ORDER BY 2",
    )
    assert [(t, int(h)) for t, h in due] == [
        ("workflow.timer.s02_reminder.due", 48),
        ("workflow.timer.s02_lockout.due", 72),
    ]


async def test_the_four_invitation_tasks_go_round_the_specialists_with_the_team_lead_as_fallback(
    db: AsyncConnection,  # noqa: F811
) -> None:
    """The reach-out, failed, bounced and lock-out tasks of Step 2 ask for round robin over the
    Onboarding Specialists and are addressed to the Team Lead when nobody holds that role. The
    other of the step (assign the case) is not given round robin."""
    found = (
        await db.exec_driver_sql(
            "SELECT a.params->>'title', a.params->>'role', a.params->>'assign_round_robin' "
            "FROM config.workflow_step_action a JOIN config.workflow_step s "
            "ON s.uid = a.workflow_step_uid JOIN config.workflow_version v "
            "ON v.uid = s.workflow_version_uid JOIN config.workflow w ON w.uid = v.workflow_uid "
            "WHERE w.workflow_key = 'onboarding_v2' AND v.status = 'published' "
            "AND s.code = 'S02' AND a.action_type = 'create_task' ORDER BY a.position"
        )
    ).all()
    by_title = {str(t): (str(role), pool) for t, role, pool in found}
    for start in ("48 hours", "The invitation call failed", "The invitation bounced", "72 hours"):
        title = next(t for t in by_title if t.startswith(start))
        assert by_title[title] == ("onboarding.team_lead", "onboarding.specialist"), title
    assert [t for t, (_, pool) in by_title.items() if pool is None] == [
        t for t in by_title if t.startswith("Assign the case")
    ]
    # "Assign the case" has the system pick the owner, and falls back to the Team Lead's pick
    (owner_pool,) = (
        await db.exec_driver_sql(
            "SELECT a.params->>'auto_assign_owner' FROM config.workflow_step_action a "
            "JOIN config.workflow_step s ON s.uid = a.workflow_step_uid "
            "JOIN config.workflow_version v ON v.uid = s.workflow_version_uid "
            "JOIN config.workflow w ON w.uid = v.workflow_uid "
            "WHERE w.workflow_key = 'onboarding_v2' AND v.status = 'published' "
            "AND s.code = 'S02' AND a.params->>'title' LIKE 'Assign the case%'"
        )
    ).one()
    assert owner_pool == "onboarding.specialist"


async def test_after_48_hours_the_team_lead_gets_a_task_and_the_customer_no_email(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
    hibcc_has_a_hin: None,
) -> None:
    case = await released(client, db, "v21-inv-2")
    await pull_back(db, case, 49)
    assert await deliver(db, case) == 1
    await settle(db, case)
    assert (await outbox_calls(db, case)).count("send_notice") == 0  # in-app only, no email
    tasks = await open_tasks(db, case)
    assert tasks["48 hours, no sign-in: reach out to the customer"] == "onboarding.team_lead"
    assert not titled(tasks, "72 hours")


async def test_one_scheduled_event_that_cannot_be_raised_is_set_aside_and_the_rest_go_on(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
    hibcc_has_a_hin: None,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.runtime import scheduled as module

    case = await released(client, db, "v21-inv-3")
    await pull_back(db, case, 73)
    real = module._raise
    calls: list[str] = []

    async def poisoned(session: Any, factory: Any, case_uid: Any, event_type: str, key: Any) -> Any:
        calls.append(event_type)
        if len(calls) == 1:
            raise RuntimeError("cannot be raised")
        return await real(session, factory, case_uid, event_type, key)

    monkeypatch.setattr(module, "_raise", poisoned)
    assert await deliver(db, case) == 1  # two were due: one delivered, one set aside
    found = await rows(
        db,
        "SELECT status, failure_reason FROM runtime.scheduled_event "
        f"WHERE onboarding_case_uid = '{case}' AND status IN ('failed', 'delivered') ORDER BY 1",
    )
    assert [(str(a), b) for a, b in found] == [("delivered", None), ("failed", "RuntimeError")]
    assert await deliver(db, case) == 0, "a failed event is not picked up again"


async def test_an_event_due_while_a_service_is_away_stays_scheduled_and_goes_out_later(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
    hibcc_has_a_hin: None,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A 503 (case-service or user-service briefly down) is not a refusal: the reminder or expiry
    is not lost, it is tried again when the service is back (PR 92 review, item 7)."""
    from app.errors import ApiError
    from app.runtime import scheduled as module

    case = await released(client, db, "v21-inv-away")
    await pull_back(db, case, 73)
    real = module._raise
    away = {"on": True}

    async def maybe_away(
        session: Any, factory: Any, case_uid: Any, event_type: str, key: Any
    ) -> Any:
        if away["on"]:
            raise ApiError(503, "service_unavailable", "A service is not answering")
        return await real(session, factory, case_uid, event_type, key)

    monkeypatch.setattr(module, "_raise", maybe_away)
    assert await deliver(db, case) == 0
    still = await rows(
        db,
        "SELECT status FROM runtime.scheduled_event "
        f"WHERE onboarding_case_uid = '{case}' AND status = 'failed'",
    )
    assert still == [], "an outage must not set an event aside as failed"
    away["on"] = False
    assert await deliver(db, case) >= 1


async def test_an_event_past_its_time_is_reported_as_overdue(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
    hibcc_has_a_hin: None,
) -> None:
    from app.runtime.scheduled import alert_overdue

    case = await released(client, db, "v21-inv-5")
    await pull_back(db, case, 49)
    overdue, failed = await alert_overdue(sessions(db), 0)
    assert overdue >= 1 and failed == 0


async def test_after_72_hours_the_link_is_locked_out_and_resend_starts_step_2_again(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
    hibcc_has_a_hin: None,
) -> None:
    case = await released(client, db, "v21-inv-3")
    await pull_back(db, case, 73)
    assert await deliver(db, case) == 2
    await settle(db, case)
    lockout = await open_tasks(db, case)
    assert titled(lockout, "72 hours")
    assert lockout[titled(lockout, "72 hours")[0]] == "onboarding.team_lead"
    await age_events(db, case)
    assert (await answer(client, db, case, "72 hours", "resend")).status_code == 200
    await settle(db, case)
    assert await run_no(db, case, "S02") == 2
    assert (await outbox_calls(db, case)).count("invite_user") == 2
    # the earlier run's clocks are cancelled and the new run has its own
    assert [s for _, s in await scheduled(db, case)].count("scheduled") == 2
    assert not titled(await open_tasks(db, case), "72 hours")  # the old task is gone


async def test_a_bounce_gives_the_team_lead_a_task_and_correcting_it_restarts_step_2(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
    hibcc_has_a_hin: None,
) -> None:
    case = await released(client, db, "v21-inv-4")
    bounce = event("okta.invitation.bounced", {"onboarding_id": case})
    assert (await post(client, bounce)).status_code == 202
    await settle(db, case)
    tasks = await open_tasks(db, case)
    bounced = titled(tasks, "The invitation bounced")
    assert bounced and tasks[bounced[0]] == "onboarding.team_lead"
    await age_events(db, case)
    assert (
        await answer(client, db, case, "The invitation bounced", "corrected")
    ).status_code == 200
    await settle(db, case)
    assert await run_no(db, case, "S02") == 2
    assert not titled(
        await open_tasks(db, case), "The invitation bounced"
    )  # the bounce is forgotten


async def test_a_failed_invitation_call_gives_a_task_to_retry_it(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
    hibcc_has_a_hin: None,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def refuse(self: object, ctx: object) -> None:
        raise PermanentFailure("the invitation service is down")

    with monkeypatch.context() as broken:
        broken.setattr(InviteUserSender, "send", refuse)
        case = await to_review(client, db, "v21-inv-5")
        await answer(client, db, case, SALES_REVIEW, "release")
        await settle(db, case)
        assert titled(await open_tasks(db, case), "The invitation call failed")
        assert await scheduled(db, case) == []  # nothing was sent, so no clocks run
    # the service is back: Retry sends the invitation again
    await age_events(db, case)
    assert (
        await answer(client, db, case, "The invitation call failed", "retry")
    ).status_code == 200
    await settle(db, case)
    assert not titled(await open_tasks(db, case), "The invitation call failed")
    assert {s for _, s in await scheduled(db, case)} == {"scheduled"}


async def test_the_customer_signing_in_completes_step_2_and_starts_step_3(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
    hibcc_has_a_hin: None,
) -> None:
    case = await released(client, db, "v21-inv-6")
    signed_in = event("portal.customer.signed_in", {"onboarding_id": case})
    assert (await post(client, signed_in)).status_code == 202
    await settle(db, case)
    status = await step_status(db, case)
    assert status["S01"] == status["S02"] == "done"
    assert status["S03"] == "started"
    assert await case_status(db, case) == "active"  # Steps 3 to 6 follow: the case is not closed
    # the 48 hour reminder and the 72 hour lock-out are cancelled, not left to arrive and be ignored
    assert await scheduled(db, case) == [
        ("workflow.timer.s02_lockout.due", "cancelled"),
        ("workflow.timer.s02_reminder.due", "cancelled"),
    ]
    # a reminder that comes due after the sign-in makes no task
    await pull_back(db, case, 100)
    await deliver(db, case)
    await settle(db, case)
    assert not titled(await open_tasks(db, case), "48 hours")


# ---- Step 3 (flow v2.3): one intake step per external team, nobody approves it
LIC = "Licensing and compliance"
AP = "Accounts payable"
LIC_ROLE = "external.licensing_compliance"
AP_ROLE = "external.accounts_payable"
LIC_DOC = "state_license_copy"
AP_DOC = "voided_check"
SECONDARY = "Invite secondary users"
APPROVE_CONTACTS = "Approve each contact"
CUSTOMER_FORM = "Customer data form: edit the data, then submit"
CREDIT_REVIEW = "Credit review of the customer's data"
# the customer roles that may sign each packet, sorted (flow v2.4)
CREDIT_SIGNERS = [AP_ROLE, "external.credit_signatory", "primary"]
GPO_SIGNERS = ["external.business_operations", "external.gpo_signatory", "primary"]
CREDIT_SIGN = "Signer: sign the Credit forms in DocuSign"
GPO_SIGN = "Signer: sign the GPO forms in DocuSign"


async def signing_roles(db: AsyncConnection, case: str, title: str) -> list[str]:  # noqa: F811
    """The roles of the open tasks with this title (``open_tasks`` keeps one row for each title)."""
    found = await rows(
        db,
        "SELECT for_role FROM runtime.task "
        f"WHERE onboarding_case_uid = '{case}' AND title = '{title}' "
        "AND status IN ('open', 'in_progress') ORDER BY for_role",
    )
    return [str(r[0]) for r in found]


async def signed_in(client: httpx.AsyncClient, db: AsyncConnection, opp: str) -> str:  # noqa: F811
    case = await released(client, db, opp)
    assert (
        await post(client, event("portal.customer.signed_in", {"onboarding_id": case}))
    ).status_code == 202
    await settle(db, case)
    return case


async def upload(client: httpx.AsyncClient, db: AsyncConnection, case: str, doc: str) -> None:  # noqa: F811
    """The portal event for a file: an upload of a team document, or the customer marking a
    document of a signing packet as signed."""
    body = event(
        "portal.document.uploaded",
        {"onboarding_id": case},
        data={"document_type": doc, "file_name": f"{doc}.pdf"},
    )
    assert (await post(client, body)).status_code == 202
    await settle(db, case)


async def doc_state(db: AsyncConnection, case: str, doc: str) -> tuple[str, bool]:  # noqa: F811
    found = await rows(
        db,
        "SELECT validation_status, signed_at IS NOT NULL FROM runtime.onboarding_case_document "
        f"WHERE onboarding_case_uid = '{case}' AND document_key = '{doc}' AND is_current",
    )
    return (str(found[0][0]), bool(found[0][1]))


async def intake_complete(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
    case: str,
    team: str,
    doc: str,
) -> None:
    """A member of the team answers the questionnaire and uploads: the validation passes and the
    team's step is done (no assignment before it, no approval after it)."""
    # the questionnaire asks for the values the rules read: the license state (Licensing and
    # compliance), the number of owners and whether the customer is existing (Accounts payable)
    answers = (
        {"license_state": "Texas"}
        if team == LIC
        else {"number_of_owners": 1, "existing_customer": False}
    )
    assert (
        await answer(
            client, db, case, f"{team}: answer the team's questionnaire", "submit", values=answers
        )
    ).status_code == 200
    await settle(db, case)
    await upload(client, db, case, doc)


async def both_teams_done(client, db, opp) -> str:  # type: ignore[no-untyped-def]  # noqa: ANN001, F811
    """Both external teams answered and their documents passed their validations."""
    case = await signed_in(client, db, opp)
    await intake_complete(client, db, case, LIC, LIC_DOC)
    await intake_complete(client, db, case, AP, AP_DOC)
    return case


async def test_step_3_starts_one_intake_step_per_external_team_and_the_secondary_users(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
    hibcc_has_a_hin: None,
) -> None:
    case = await signed_in(client, db, "v22-s3-1")
    status = await step_status(db, case)
    assert status["S03"] == status["S31"] == status["S32"] == "started"
    tasks = await open_tasks(db, case)
    # each team's task goes straight to the team: the primary user assigns and answers nothing
    (lic,) = titled(tasks, f"{LIC}: answer the team's questionnaire")
    (ap,) = titled(tasks, f"{AP}: answer the team's questionnaire")
    assert tasks[lic] == LIC_ROLE and tasks[ap] == AP_ROLE
    assert not titled(tasks, f"{LIC}: assign") and not titled(tasks, f"{AP}: assign")
    assert tasks[titled(tasks, SECONDARY)[0]] == "primary"
    assert not titled(tasks, APPROVE_CONTACTS)
    assert not any(s in status for s in ("S04", "S07"))  # the old Documents step is gone


async def test_a_member_answers_and_uploads_and_the_step_is_done_without_an_approval(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
    hibcc_has_a_hin: None,
) -> None:
    case = await signed_in(client, db, "v22-s3-2")
    tasks = await open_tasks(db, case)
    (questionnaire,) = titled(tasks, f"{LIC}: answer the team's questionnaire")
    assert not titled(tasks, f"{AP}: upload")  # the other team is untouched
    assert (
        await answer(
            client, db, case, questionnaire[:30], "submit", values={"license_state": "Texas"}
        )
    ).status_code == 200
    await settle(db, case)
    tasks = await open_tasks(db, case)
    (upload_task,) = titled(tasks, f"{LIC}: upload")
    assert tasks[upload_task] == LIC_ROLE
    await upload(client, db, case, LIC_DOC)
    assert await doc_state(db, case, LIC_DOC) == ("passed", False)
    tasks = await open_tasks(db, case)
    assert not titled(tasks, f"{LIC}: upload")  # closed by itself when the check passed
    assert not titled(tasks, f"{LIC}: approve")  # nobody approves the intake (flow v2.3)
    assert not [t for t, role in tasks.items() if t.startswith(LIC) and role == "primary"]
    status = await step_status(db, case)
    assert status["S31"] == "done" and status["S32"] == "started" and status["S03"] == "started"


async def test_a_failed_document_check_asks_for_a_new_upload_and_restarts_only_that_team(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
    hibcc_has_a_hin: None,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def refuse(self: Any, document_type: str, file_name: str) -> bool:
        return False

    case = await signed_in(client, db, "v22-s3-3")
    with monkeypatch.context() as m:
        m.setattr("app.adapters.documents.SimulatedDocumentClient.check", refuse)
        await intake_complete(client, db, case, LIC, LIC_DOC)
    assert await doc_state(db, case, LIC_DOC) == ("discrepancy", False)
    tasks = await open_tasks(db, case)
    assert titled(tasks, f"{LIC}: the validation of")  # upload it again
    assert not titled(tasks, f"{LIC}: upload") and not titled(tasks, f"{LIC}: approve")
    assert await run_no(db, case, "S31") == 2 and await run_no(db, case, "S32") == 1
    await upload(client, db, case, LIC_DOC)  # the simulated check passes now
    assert await doc_state(db, case, LIC_DOC) == ("passed", False)
    tasks = await open_tasks(db, case)
    assert not titled(tasks, f"{LIC}: the validation of")  # closed by the new upload
    assert (await step_status(db, case))["S31"] == "done"  # done on the pass, no approval


async def test_every_team_intake_passed_classifies_the_answers_and_finishes_step_3(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
    hibcc_has_a_hin: None,
) -> None:
    case = await signed_in(client, db, "v22-s3-5")
    await intake_complete(client, db, case, AP, AP_DOC)
    status = await step_status(db, case)
    # Credit waits for the whole intake, classified (flow v2.4, as the playback page draws it)
    assert status["S32"] == "done" and status.get("S41") != "started"
    assert "intake.classify" not in await outbox_calls(db, case)
    await intake_complete(client, db, case, LIC, LIC_DOC)
    assert "intake.classify" in await outbox_calls(db, case)
    status = await step_status(db, case)
    assert status["S31"] == "done" and status["S03"] == "done"
    # GPO enrollment needs the HIN and the classified intake; Credit the classified intake (v2.4)
    assert status["S44"] == "started" and status["S41"] == "started"
    assert await case_status(db, case) == "active"


async def test_technology_gets_a_send_and_a_read_only_task_after_credit_is_green(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
    hibcc_has_a_hin: None,
) -> None:
    """Flow v2.4: Technology starts after Credit is green (not when the intake is classified). The
    system sends the setup information once (a mock), the step is done, and the team has a
    read-only task to read it. It does not block the case."""
    case = await credit_reviewed(client, db, "v24-tech-1")
    # Credit is not green yet
    assert "technology.send_setup_info" not in await outbox_calls(db, case)
    for doc in ("credit_application", "personal_guarantee"):
        await upload(client, db, case, doc)
    calls = await outbox_calls(db, case)
    assert calls.count("technology.send_setup_info") == 1
    assert (await step_status(db, case))["S47"] == "done"
    tasks = await open_tasks(db, case)
    assert titled(tasks, "Technology: read the setup information")
    assert [t for t, role in tasks.items() if role == "technology.specialist"]


async def test_contacts_the_customer_adds_need_no_approval(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
    hibcc_has_a_hin: None,
) -> None:
    case = await signed_in(client, db, "v22-s3-6")
    assert (await answer(client, db, case, SECONDARY, "added")).status_code == 200
    await settle(db, case)
    assert not titled(await open_tasks(db, case), APPROVE_CONTACTS)  # flow v2.3: nobody approves


# ---- Step 4 (flow v2.3): the functions and the signing
async def credit_reviewed(client, db, opp) -> str:  # type: ignore[no-untyped-def]  # noqa: ANN001, F811
    case = await both_teams_done(client, db, opp)
    assert (await answer(client, db, case, CREDIT_REVIEW, "reviewed")).status_code == 200
    await settle(db, case)
    return case


async def test_credit_signing_is_one_task_for_each_signer_and_waits_for_every_document(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
    hibcc_has_a_hin: None,
) -> None:
    case = await credit_reviewed(client, db, "v22-s4-1")
    status = await step_status(db, case)
    assert status["S42"] == "started" and status["S41"] == "started"
    # the same task for each signer persona that has a role: any one of them signs
    assert await signing_roles(db, case, CREDIT_SIGN) == CREDIT_SIGNERS
    assert "docusign.send_prefilled_form" in await outbox_calls(db, case)
    await upload(client, db, case, "credit_application")
    assert await doc_state(db, case, "credit_application") == ("passed", True)
    assert CREDIT_SIGN in await open_tasks(db, case)  # one of two: the task waits
    await upload(client, db, case, "personal_guarantee")
    assert await signing_roles(db, case, CREDIT_SIGN) == []  # all signed: closed for every signer
    status = await step_status(db, case)
    assert status["S42"] == "done" and status["S41"] == "done"
    calls = await outbox_calls(db, case)
    assert calls.count("docusign.check_signature") == 2
    # Customer Success starts after Credit (v2.4)
    assert titled(await open_tasks(db, case), "Customer Success: read")


async def test_declining_the_optional_guarantee_completes_the_credit_packet(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
    hibcc_has_a_hin: None,
) -> None:
    """The personal guarantee is optional: the customer may decline it (Q11). Signed first, then
    declined, the packet is complete and the task closes for every signer."""
    case = await credit_reviewed(client, db, "v23-s4-decline")
    await upload(client, db, case, "credit_application")
    assert await signing_roles(db, case, CREDIT_SIGN) == CREDIT_SIGNERS
    declined = event("portal.credit_guarantee.declined", {"onboarding_id": case})
    assert (await post(client, declined)).status_code == 202
    await settle(db, case)
    assert await signing_roles(db, case, CREDIT_SIGN) == []
    assert (await step_status(db, case))["S42"] == "done"


async def test_a_docusign_decline_webhook_completes_the_credit_packet(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
    hibcc_has_a_hin: None,
) -> None:
    """Flow v2.4: DocuSign tells OnBoard (a webhook) that the customer declined the optional
    guarantee. It has the same effect as the earlier customer decline: the packet is complete
    and the signing task closes for every signer."""
    case = await credit_reviewed(client, db, "v24-s4-decline-hook")
    await upload(client, db, case, "credit_application")
    assert await signing_roles(db, case, CREDIT_SIGN) == CREDIT_SIGNERS
    declined = event("docusign.document.declined", {"onboarding_id": case})
    assert (await post(client, declined)).status_code == 202
    await settle(db, case)
    assert await signing_roles(db, case, CREDIT_SIGN) == []
    assert (await step_status(db, case))["S42"] == "done"


async def test_mdm_starts_without_waiting_for_gpo(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
    hibcc_has_a_hin: None,
) -> None:
    """Flow v2.3 (Q7): MDM is called when Credit is complete, pricing is in and the intake is
    classified. GPO enrollment (which waits for the SAP number) is not a condition."""
    case = await credit_reviewed(client, db, "v23-mdm-1")
    for doc in ("credit_application", "personal_guarantee"):
        await upload(client, db, case, doc)
    assert "S43" not in await step_status(db, case)  # pricing is not loaded yet
    pricing = event("salesforce.pricing.approved", {"onboarding_id": case})
    assert (await post(client, pricing)).status_code == 202
    await settle(db, case)
    status = await step_status(db, case)
    assert status["S43"] == "started"
    assert titled(await open_tasks(db, case), "MDM: review and create")


async def test_a_signature_that_is_not_valid_leaves_that_document_open_and_keeps_the_rest(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
    hibcc_has_a_hin: None,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def not_valid(self: Any, document_type: str) -> bool:
        return document_type != "credit_application"

    case = await credit_reviewed(client, db, "v22-s4-2")
    with monkeypatch.context() as m:
        m.setattr("app.adapters.signatures.SimulatedSignatureClient.check", not_valid)
        await upload(client, db, case, "personal_guarantee")
        await upload(client, db, case, "credit_application")
    assert await doc_state(db, case, "personal_guarantee") == ("passed", True)  # kept
    assert await doc_state(db, case, "credit_application") == ("discrepancy", False)  # open
    assert await run_no(db, case, "S42") == 2
    assert CREDIT_SIGN in await open_tasks(db, case)  # the task is still there, not completed
    await upload(client, db, case, "credit_application")  # signed again: DocuSign confirms
    assert CREDIT_SIGN not in await open_tasks(db, case)
    assert (await step_status(db, case))["S42"] == "done"


async def test_the_gpo_packet_has_three_documents_and_customer_center_does_not_wait_for_it(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
    hibcc_has_a_hin: None,
) -> None:
    case = await credit_reviewed(client, db, "v22-s4-3")
    for doc in ("credit_application", "personal_guarantee"):
        await upload(client, db, case, doc)
    number = event(
        "salesforce.account.number_returned",
        {"onboarding_id": case},
        values={"sap_account_number": "0001234567"},
    )
    assert (await post(client, number)).status_code == 202
    await settle(db, case)
    assert (await step_status(db, case))["S44"] == "started"
    assert (await answer(client, db, case, "GPO enrollment review", "reviewed")).status_code == 200
    await settle(db, case)
    tasks = await open_tasks(db, case)
    assert GPO_SIGN in tasks  # one task for each signer persona that has a role
    assert await signing_roles(db, case, GPO_SIGN) == GPO_SIGNERS
    calls = await outbox_calls(db, case)
    assert "docusign.send_prefilled_form" in calls and "docusign.send_declarations" in calls
    assert not titled(tasks, "Manufacturer declaration review")
    for doc in ("gpo_enrollment_form", "declaration_merck"):
        await upload(client, db, case, doc)
    assert GPO_SIGN in await open_tasks(db, case)
    await upload(client, db, case, "declaration_pfizer")
    tasks = await open_tasks(db, case)
    assert GPO_SIGN not in tasks
    assert titled(tasks, "Manufacturer declaration")
    assert not titled(tasks, "Request Customer Center"), "the request is automatic (flow v2.4)"
    status = await step_status(db, case)
    assert status["S45"] == "done" and status["S44"] == "done"
    assert status["S48"] == "done", "Customer Success started after Credit, not the GPO packet"
    assert "S43" not in status  # MDM waits for the pricing, not for GPO


async def offered(client: httpx.AsyncClient, case: str) -> set[str]:  # noqa: F811
    """The events the Runner offers under "Play an event": what a started step waits for."""
    response = await client.get(f"/cases/{case}")
    assert response.status_code == 200, response.text
    return {e["event_type"] for e in response.json()["expected_events"]}


async def test_the_runner_offers_only_the_events_the_state_of_the_case_waits_for(
    db: AsyncConnection,  # noqa: F811
    hibcc_has_a_hin: None,
) -> None:
    async with build_client(db, console_api_enabled=True) as screen:
        case = await released(screen, db, "v21-play-1")
        assert "portal.customer.signed_in" in await offered(screen, case)
        assert "portal.team_lic.assigned" not in await offered(screen, case)
        assert (
            await post(screen, event("portal.customer.signed_in", {"onboarding_id": case}))
        ).status_code == 202
        await settle(db, case)
        now = await offered(screen, case)
        assert "portal.customer.signed_in" not in now  # it came: it is not offered again
        assert "portal.team_lic.approved" not in now  # nobody approves an intake any more
        assert "portal.team_lic.assigned" not in now  # nor assigns it
        assert "portal.intake.closed" not in now  # the event of the old intake is gone


# ---------------------------------------------------------------- time and a hold
async def hold(client: httpx.AsyncClient, db: AsyncConnection, case: str) -> None:  # noqa: F811
    held = event(
        "command_center.onboarding.held",
        {"onboarding_id": case},
        actor="a.b",
        reason="awaiting_customer",
    )
    assert (await post(client, held)).status_code == 202
    await settle(db, case)
    assert await case_status(db, case) == "on_hold"


async def test_a_reminder_that_comes_due_during_a_hold_waits_and_is_made_after_the_resume(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
    hibcc_has_a_hin: None,
) -> None:
    case = await released(client, db, "v21-hold-1")
    await hold(client, db, case)
    await pull_back(db, case, 49)
    assert await deliver(db, case) == 1  # the 48 hour reminder comes due
    await settle(db, case)
    assert not titled(await open_tasks(db, case), "48 hours"), "nothing is made while on hold"

    resumed = event("command_center.onboarding.resumed", {"onboarding_id": case}, actor="a.b")
    assert (await post(client, resumed)).status_code == 202
    await settle(db, case)
    assert await case_status(db, case) == "active"
    # In the V1 workflow a reminder that came due during a hold was dropped. Here the controller
    # evaluates again on the resume and the clock has run out, so the task is made then. Which is
    # wanted is not decided: this records what happens.
    assert titled(await open_tasks(db, case), "48 hours")


async def test_the_lockout_that_comes_due_during_a_hold_is_answered_after_the_resume(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
    hibcc_has_a_hin: None,
) -> None:
    case = await released(client, db, "v21-hold-2")
    await hold(client, db, case)
    await pull_back(db, case, 73)
    assert await deliver(db, case) == 2  # both clocks are due
    await settle(db, case)
    assert not titled(await open_tasks(db, case), "72 hours"), "nothing is made while on hold"
    resumed = event("command_center.onboarding.resumed", {"onboarding_id": case}, actor="a.b")
    assert (await post(client, resumed)).status_code == 202
    await settle(db, case)
    assert titled(await open_tasks(db, case), "72 hours")  # V1 answered it during the hold


# ---------------------------------------------------------------- a timer carried by Service Bus
async def reminder_row(db: AsyncConnection, case: str) -> tuple[str, str]:  # noqa: F811
    """The 48 hour timer's dedupe key and its status."""
    found = await rows(
        db,
        "SELECT dedupe_key, status FROM runtime.scheduled_event "
        f"WHERE onboarding_case_uid = '{case}' AND event_type = 'workflow.timer.s02_reminder.due'",
    )
    return str(found[0][0]), str(found[0][1])


def timer_event(case: str, dedupe_key: str) -> dict[str, Any]:
    return {
        "event_type": "workflow.timer.s02_reminder.due",
        "dedupe_key": dedupe_key,
        "subject": {"onboarding_id": case},
    }


async def test_an_event_with_a_scheduled_rows_key_marks_the_row_delivered(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
    hibcc_has_a_hin: None,
) -> None:
    case = await released(client, db, "v21-sb-1")
    key, status = await reminder_row(db, case)
    assert status == "scheduled"
    assert (await post(client, timer_event(case, key))).status_code == 202
    assert (await reminder_row(db, case)) == (key, "delivered")


async def test_the_same_timer_sent_twice_is_one_inbox_row_and_one_delivered_row(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
    hibcc_has_a_hin: None,
) -> None:
    case = await released(client, db, "v21-sb-2")
    key, _ = await reminder_row(db, case)
    assert (await post(client, timer_event(case, key))).status_code == 202
    assert (await post(client, timer_event(case, key))).status_code == 200  # a duplicate
    inbox = await rows(db, f"SELECT count(*) FROM runtime.event_inbox WHERE dedupe_key = '{key}'")
    assert inbox == [(1,)]
    assert (await reminder_row(db, case)) == (key, "delivered")


async def test_a_cancelled_scheduled_row_stays_cancelled_and_its_event_is_not_stored(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
    hibcc_has_a_hin: None,
) -> None:
    case = await released(client, db, "v21-sb-3")
    key, _ = await reminder_row(db, case)
    await db.exec_driver_sql(
        f"UPDATE runtime.scheduled_event SET status = 'cancelled' WHERE dedupe_key = '{key}'"
    )
    response = await post(client, timer_event(case, key))
    assert response.status_code == 200
    assert response.json()["status"] == "ignored"
    assert (await reminder_row(db, case)) == (key, "cancelled")
    inbox = await rows(db, f"SELECT count(*) FROM runtime.event_inbox WHERE dedupe_key = '{key}'")
    assert inbox == [(0,)]


async def test_the_old_runs_lockout_arriving_after_a_restart_makes_no_72_hour_task(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
    hibcc_has_a_hin: None,
) -> None:
    case = await released(client, db, "v21-sb-4")
    old = await rows(
        db,
        "SELECT dedupe_key FROM runtime.scheduled_event "
        f"WHERE onboarding_case_uid = '{case}' AND event_type = 'workflow.timer.s02_lockout.due'",
    )
    old_key = str(old[0][0])
    bounce = event("okta.invitation.bounced", {"onboarding_id": case})
    assert (await post(client, bounce)).status_code == 202
    await settle(db, case)
    await age_events(db, case)
    assert (
        await answer(client, db, case, "The invitation bounced", "corrected")
    ).status_code == 200
    await settle(db, case)
    assert await run_no(db, case, "S02") == 2
    late = {
        "event_type": "workflow.timer.s02_lockout.due",
        "dedupe_key": old_key,
        "subject": {"onboarding_id": case},
    }
    assert (await post(client, late)).status_code == 200  # the old clock was cancelled
    await settle(db, case)
    assert not titled(await open_tasks(db, case), "72 hours")


async def test_a_timer_arriving_after_the_customer_signed_in_makes_no_48_hour_task(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
    hibcc_has_a_hin: None,
) -> None:
    case = await released(client, db, "v21-sb-5")
    key, _ = await reminder_row(db, case)
    signed = event("portal.customer.signed_in", {"onboarding_id": case})
    assert (await post(client, signed)).status_code == 202
    await settle(db, case)
    assert (await reminder_row(db, case)) == (key, "cancelled")
    assert (await post(client, timer_event(case, key))).status_code == 200
    await settle(db, case)
    assert not titled(await open_tasks(db, case), "48 hours")


async def test_an_event_of_one_case_with_another_cases_timer_key_leaves_that_row_scheduled(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
    hibcc_has_a_hin: None,
) -> None:
    case_a = await released(client, db, "v21-sb-6a")
    case_b = await released(client, db, "v21-sb-6b")
    key_b, _ = await reminder_row(db, case_b)
    assert (await post(client, timer_event(case_a, key_b))).status_code in (200, 202)
    assert (await reminder_row(db, case_b)) == (key_b, "scheduled")


async def test_step_3_raises_no_generic_document_upload_for_the_primary_user(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
    hibcc_has_a_hin: None,
) -> None:
    """Flow v2.4: no "Upload W-9" or other archetype document task; only the teams' own uploads."""
    case = await signed_in(client, db, "v24-s3-nogeneric")
    await settle(db, case)
    assert not [t for t in await open_tasks(db, case) if t.startswith("Upload ")]
