"""The Workflow Runner's APIs against the Provider Solutions workflow, published.

Uses the fixtures of ``test_event_api``: the seed and publish scripts run once in a transaction that
is never committed, and each test works inside a savepoint that is rolled back.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from typing import Any

import httpx
import pytest_asyncio
from sqlalchemy.ext.asyncio import AsyncConnection

from app.callers import BFF_INTERNAL
from itests.helpers import post_and_settle
from itests.test_evaluation import evaluate
from itests.test_event_api import (  # noqa: F401  (fixtures)
    EMAIL,
    build_client,
    event,
    post,
    start_event,
)

RELEASED = "command_center.case.released"


@pytest_asyncio.fixture
async def screen(db: AsyncConnection) -> AsyncIterator[httpx.AsyncClient]:  # noqa: F811
    async with build_client(db, test_ui_enabled=True) as c:
        yield c


async def begin(screen: httpx.AsyncClient, opportunity: str = "006-ui-1") -> str:
    response = await post(screen, start_event(opportunity))
    assert response.status_code == 202, response.text
    return str(response.json()["onboarding_case_uid"])


async def detail(screen: httpx.AsyncClient, onboarding: str) -> dict[str, Any]:
    response = await screen.get(f"/test-ui/api/workflows/{onboarding}")
    assert response.status_code == 200, response.text
    body: dict[str, Any] = response.json()
    return body


def states(body: dict[str, Any]) -> dict[str, str]:
    return {s["code"]: s["state"] for s in body["steps"]}


async def test_the_page_and_its_apis_exist_only_when_switched_on(db: AsyncConnection) -> None:  # noqa: F811
    async with build_client(db) as off:
        assert (await off.get("/wf-runner")).status_code == 404
        assert (await off.get("/test-ui")).status_code == 404
        assert (await off.get("/test-ui/api/workflows")).status_code == 404


async def test_the_page_is_served(screen: httpx.AsyncClient) -> None:
    response = await screen.get("/wf-runner")
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/html")
    assert "Active workflow" in response.text


async def test_the_old_address_of_the_page_sends_you_to_the_new_one(
    screen: httpx.AsyncClient,
) -> None:
    response = await screen.get("/test-ui")
    assert response.status_code == 307
    assert response.headers["location"] == "/wf-runner"


async def test_the_page_has_three_tabs_and_the_start_panel_has_its_own(
    screen: httpx.AsyncClient,
) -> None:
    page = (await screen.get("/wf-runner")).text
    tabs = [t for t in ("wf", "start", "inbox", "types") if f'data-tab="{t}"' in page]
    assert tabs == ["wf", "start", "inbox"], "no Event types tab"
    assert "Event types" not in page and 'id="start"' in page
    assert "<details" not in page, "the start panel is a tab now, not a fold-out"


async def test_the_page_has_the_full_payload_editor(screen: httpx.AsyncClient) -> None:
    page = (await screen.get("/wf-runner")).text
    assert "Show full payload" in page, "the start panel opens the whole event"
    assert "function payloadEditor" in page and "Fire this payload" in page
    assert "See and edit the whole event before it is sent" in page, "each table row too"


async def test_the_apis_need_the_service_token(db: AsyncConnection) -> None:  # noqa: F811
    async with build_client(db, test_ui_enabled=True, service_tokens={BFF_INTERNAL: "s3cret"}) as c:
        assert (await c.get("/wf-runner")).status_code == 200, "the page itself holds no secret"
        assert (await c.get("/test-ui/api/workflows")).status_code == 401
        ok = await c.get("/test-ui/api/workflows", headers={"X-Service-Token": "s3cret"})
        assert ok.status_code == 200


async def test_a_started_onboarding_is_listed_as_active(screen: httpx.AsyncClient) -> None:
    onboarding = await begin(screen)
    items = (await screen.get("/test-ui/api/workflows")).json()
    mine = [i for i in items if i["onboarding_id"] == onboarding]
    assert len(mine) == 1
    assert mine[0]["opportunity_id"] == "006-ui-1"
    assert mine[0]["status"] == "active"
    assert mine[0]["customer_type"] == "independent_pharmacy"


async def test_after_the_start_event_the_state_is_shown_step_by_step(
    screen: httpx.AsyncClient,
) -> None:
    body = await detail(screen, await begin(screen))
    assert body["snapshot_ok"] and len(body["snapshot_sha256"]) == 64
    assert body["status"] == "active"
    steps = states(body)
    assert steps["S01"] == "in_progress", "done when the case is released"
    assert body["step_instances"] == [], "no step is saved until the controller starts one"
    assert steps["S02"] == "waiting", "it waits for the release"
    assert body["facts"]["released"] is False
    assert "salesforce.opportunity.secure_voc" in body["events_seen"]


async def test_no_event_is_offered_until_the_controller_has_started_the_steps(
    screen: httpx.AsyncClient,
) -> None:
    body = await detail(screen, await begin(screen))
    assert body["step_instances"] == []
    assert body["expected_events"] == [], "nothing is waiting for anything yet"


async def test_it_lists_the_event_that_would_move_it_on(
    screen: httpx.AsyncClient,
    db: AsyncConnection,  # noqa: F811
) -> None:
    onboarding = await begin(screen)
    await evaluate(db, onboarding)
    body = await detail(screen, onboarding)
    offers = [e for e in body["expected_events"] if e["event_type"] == RELEASED]
    assert [(o["status"], o["for_steps"]) for o in offers] == [(None, ["S01"])]
    assert "event: command_center.case.released" in offers[0]["for_needs"]
    assert "salesforce.opportunity.secure_voc" not in {
        e["event_type"] for e in body["expected_events"]
    }, "a start event is never offered for an onboarding that exists"


async def test_firing_the_offered_event_moves_the_onboarding_on(
    screen: httpx.AsyncClient,
    db: AsyncConnection,  # noqa: F811
) -> None:
    onboarding = await begin(screen)
    fired = await post(screen, event(RELEASED, {"onboarding_id": onboarding}, actor="test-ui"))
    assert fired.status_code == 202, fired.text
    await evaluate(db, onboarding)
    body = await detail(screen, onboarding)
    assert states(body)["S01"] == "done" and states(body)["S02"] == "in_progress"
    assert body["facts"]["released"] is True
    assert [(d["kind"], d["outcome"], d["decided_by"]) for d in body["decisions"]] == [
        ("launch", "confirmed", "test-ui")
    ]
    assert RELEASED in body["events_seen"]
    assert not [e for e in body["expected_events"] if e["event_type"] == RELEASED]


async def test_personal_data_is_not_shown(screen: httpx.AsyncClient) -> None:
    onboarding = await begin(screen)
    response = await screen.get(f"/test-ui/api/workflows/{onboarding}")
    assert EMAIL not in response.text
    inbox = await screen.get("/test-ui/api/inbox")
    assert EMAIL not in inbox.text


async def test_an_unknown_onboarding_is_a_404(screen: httpx.AsyncClient) -> None:
    response = await screen.get("/test-ui/api/workflows/00000000-0000-0000-0000-00000000dead")
    assert response.status_code == 404
    assert response.json()["error"]["code"] == "onboarding_not_found"


async def test_the_inbox_shows_the_events_of_one_onboarding_or_all(
    screen: httpx.AsyncClient,
) -> None:
    first, second = await begin(screen, "006-ui-a"), await begin(screen, "006-ui-b")
    one = (await screen.get("/test-ui/api/inbox", params={"onboarding_id": first})).json()
    assert [(i["event_type"], i["opportunity_id"]) for i in one] == [
        ("salesforce.opportunity.secure_voc", "006-ui-a")
    ]
    everyone = {i["opportunity_id"] for i in (await screen.get("/test-ui/api/inbox")).json()}
    assert {"006-ui-a", "006-ui-b"} <= everyone
    assert second


async def test_the_event_types_list_the_actions_each_one_runs(screen: httpx.AsyncClient) -> None:
    types = {t["event_type"]: t for t in (await screen.get("/test-ui/api/event-types")).json()}
    assert RELEASED in types and "portal.customer.signed_in" in types
    assert types["salesforce.opportunity.secure_voc"]["actions"][:3] == [
        "check_start_event",
        "create_tenant",
        "create_onboarding",
    ]


async def test_once_released_it_offers_what_step_two_waits_for(
    screen: httpx.AsyncClient,
    db: AsyncConnection,  # noqa: F811
) -> None:
    onboarding = await begin(screen)
    assert (
        await post(screen, event(RELEASED, {"onboarding_id": onboarding}, actor="test-ui"))
    ).status_code == 202
    await evaluate(db, onboarding)
    body = await detail(screen, onboarding)
    assert states(body)["S02"] == "in_progress"
    offers = [e for e in body["expected_events"] if e["event_type"] == "portal.customer.signed_in"]
    assert [e["for_steps"] for e in offers] == [["S02"]]
    assert not offers[0]["sends_values"]


async def test_firing_a_lookup_result_records_it_and_an_other_field_is_refused(
    screen: httpx.AsyncClient,
) -> None:
    onboarding = await begin(screen)
    subject = {"onboarding_id": onboarding}
    refused = await post(
        screen,
        event("adapters.lookup.responded", subject, status="found", values={"specialty": "x"}),
    )
    assert refused.status_code == 422
    assert refused.json()["error"]["code"] == "values_not_allowed"
    ok = await post(
        screen,
        event(
            "adapters.lookup.responded", subject, status="found", values={"npi_result": {"ok": 1}}
        ),
    )
    assert ok.status_code == 202, ok.text
    values = {v["field_key"] for v in (await detail(screen, onboarding))["values"]}
    assert "npi_result" in values


async def test_the_start_options_name_the_start_event_and_the_customer_types(
    screen: httpx.AsyncClient,
) -> None:
    body = (await screen.get("/test-ui/api/start-options")).json()
    assert body["event_type"] == "salesforce.opportunity.secure_voc"
    assert "independent_pharmacy" in body["customer_types"]


# ----------------------------------------------------------------- the table of events that fit
async def test_each_offered_event_says_what_to_send_with_a_sample_to_edit(
    screen: httpx.AsyncClient,
    db: AsyncConnection,  # noqa: F811
) -> None:
    onboarding = await begin(screen, "006-ui-tpl")
    await evaluate(db, onboarding)
    offers = {
        (e["event_type"], e["status"]): e
        for e in (await detail(screen, onboarding))["expected_events"]
    }
    release = offers[(RELEASED, None)]
    assert not release["sends_values"] and release["values_template"] == {}
    assert not release["sends_identifiers"] and release["identifiers_template"] == {}


async def test_an_event_leaves_the_table_once_it_has_done_its_job(
    screen: httpx.AsyncClient,
    db: AsyncConnection,  # noqa: F811
) -> None:
    onboarding = await begin(screen, "006-ui-gone")
    await evaluate(db, onboarding)
    fired = event(RELEASED, {"onboarding_id": onboarding}, actor="test-ui")
    assert (await post(screen, fired)).status_code == 202
    await evaluate(db, onboarding)
    body = await detail(screen, onboarding)
    assert not [e for e in body["expected_events"] if e["event_type"] == RELEASED]
    assert [e["event_type"] for e in body["expected_events"]], "the others are still waited for"


async def test_the_onboarding_shows_its_tenant_code(screen: httpx.AsyncClient) -> None:
    onboarding = await begin(screen, "006-ui-code")
    body = await detail(screen, onboarding)
    assert body["tenant_code"].startswith("OPP_006_UI_CODE_")


async def test_the_start_panel_can_preview_the_tenant_code_and_what_the_simulated_hibcc_says(
    screen: httpx.AsyncClient,
) -> None:
    async def preview(opportunity: str) -> dict[str, Any]:
        response = await screen.get(
            "/test-ui/api/tenant-code", params={"opportunity_id": opportunity}
        )
        assert response.status_code == 200, response.text
        body: dict[str, Any] = response.json()
        return body

    odd = await preview("006-7003")
    assert (
        odd["tenant_code"] == "OPP_006_7003_0AF25DF3" and odd["simulated_hibcc_finds_a_hin"] is True
    )
    even = await preview("006-7008")
    assert (
        even["tenant_code"] == "OPP_006_7008_E13AA160"
        and even["simulated_hibcc_finds_a_hin"] is False
    )
    letter = await preview("006-7001")
    assert letter["tenant_code"].endswith("F") and letter["simulated_hibcc_finds_a_hin"] is False
    started = await begin(screen, "006-7003")
    assert (await detail(screen, started))["tenant_code"] == odd["tenant_code"], "the same code"
    assert (
        await screen.get("/test-ui/api/tenant-code", params={"opportunity_id": ""})
    ).status_code == 422


# ------------------------------------------------------------- what each queued action is
async def test_each_queued_action_says_what_it_is_not_only_its_type_and_queue(
    screen: httpx.AsyncClient,
    db: AsyncConnection,  # noqa: F811
) -> None:
    onboarding = await begin(screen, "006-ui-what")
    assert (
        await post(screen, event(RELEASED, {"onboarding_id": onboarding}, actor="test-ui"))
    ).status_code == 202
    await evaluate(db, onboarding)
    queued = (await detail(screen, onboarding))["actions_queued"]
    seen = {(a["step"], a["action_type"], a["what"], a["goes_to"]) for a in queued}
    assert (
        "S02",
        "create_task",
        "Create the shell account (stub values) in SAP",
        "mdm.specialist",
    ) in seen
    assert ("S02", "invite_user", "Invite the primary contact", "primary contact") in seen
    assert ("S01", "call_adapter", "onboard.create_account", "onboard") in seen
    assert all(a["what"] for a in queued), "nothing is left as just a type"


async def test_two_tasks_for_the_same_role_or_step_are_told_apart_by_what_they_are(
    screen: httpx.AsyncClient,
    db: AsyncConnection,  # noqa: F811
) -> None:
    onboarding = await begin(screen, "006-ui-two")
    assert (
        await post(screen, event(RELEASED, {"onboarding_id": onboarding}, actor="test-ui"))
    ).status_code == 202
    await evaluate(db, onboarding)
    queued = (await detail(screen, onboarding))["actions_queued"]
    tasks = [
        (a["step"], a["what"], a["goes_to"]) for a in queued if a["action_type"] == "create_task"
    ]
    assert sorted(tasks) == [
        (
            "S02",
            "Assign the case: pick the Onboarding Specialist who owns it",
            "onboarding.team_lead",
        ),
        ("S02", "Create the shell account (stub values) in SAP", "mdm.specialist"),
    ], "the two tasks of one step are not the same row"


async def test_what_a_queued_action_shows_holds_no_personal_data(
    screen: httpx.AsyncClient,
    db: AsyncConnection,  # noqa: F811
) -> None:
    onboarding = await begin(screen, "006-ui-pii")
    await evaluate(db, onboarding)
    text = (await screen.get(f"/test-ui/api/workflows/{onboarding}")).text
    queued = (await detail(screen, onboarding))["actions_queued"]
    assert queued and EMAIL not in str(queued), "the task context and lookup inputs are not shown"
    assert text.count(EMAIL) == 0


async def test_the_salesforce_id_check_tells_a_customer_a_site_and_a_new_id_apart(
    screen: httpx.AsyncClient,
    db: AsyncConnection,  # noqa: F811
) -> None:
    started = start_event(
        "006-ui-sfid",
        tenant={"name": "Patel Ophthalmology", "salesforce_account_id": "001-UI-CUSTOMER"},
        accounts=[
            {"key": "parent", "name": "Patel Ophthalmology"},
            {"key": "site_1", "name": "North", "parent": "parent", "salesforce_id": "001-UI-SITE"},
        ],
    )
    await post_and_settle(screen, db, started)

    async def check(sf_id: str) -> dict[str, Any]:
        response = await screen.get("/test-ui/api/salesforce-id", params={"id": sf_id})
        assert response.status_code == 200, response.text
        body: dict[str, Any] = response.json()
        return body

    customer = await check("001-UI-CUSTOMER")
    assert (customer["kind"], customer["name"], customer["onboardings"]) == (
        "customer",
        "Patel Ophthalmology",
        1,
    )
    site = await check("001-UI-SITE")
    assert (site["kind"], site["name"], site["opportunity_id"]) == (
        "account",
        "North",
        "006-ui-sfid",
    )
    assert (await check("001-NOBODY"))["kind"] == "new"


async def test_the_release_is_offered_first_and_then_what_step_two_waits_for(
    screen: httpx.AsyncClient,
    db: AsyncConnection,  # noqa: F811
) -> None:
    onboarding = await begin(screen, "006-ui-invite")
    await evaluate(db, onboarding)
    before = {e["event_type"] for e in (await detail(screen, onboarding))["expected_events"]}
    assert RELEASED in before, "the release is what Step 1 waits for"
    assert "portal.customer.signed_in" not in before, "Step 2 has not started"
    released = event(RELEASED, {"onboarding_id": onboarding}, actor="test-ui")
    assert (await post(screen, released)).status_code == 202
    await evaluate(db, onboarding)
    after = {e["event_type"] for e in (await detail(screen, onboarding))["expected_events"]}
    assert "portal.customer.signed_in" in after, "released: the customer can now sign in"
    assert RELEASED not in after, "and the release is not offered again"


async def test_the_detail_has_no_temporal_link_when_the_runner_is_not_on_temporal(
    screen: httpx.AsyncClient,
) -> None:
    body = await detail(screen, await begin(screen, "006-ui-temporal-link"))
    assert body["temporal_url"] is None
