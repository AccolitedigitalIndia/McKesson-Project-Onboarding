"""The test screen's APIs against the Provider Solutions workflow, published.

Uses the fixtures of ``test_event_api``: the seed and publish scripts run once in a transaction that
is never committed, and each test works inside a savepoint that is rolled back.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from typing import Any

import httpx
import pytest_asyncio
from sqlalchemy.ext.asyncio import AsyncConnection

from tests.integration.test_event_api import (  # noqa: F401  (fixtures)
    EMAIL,
    build_client,
    db,
    event,
    post,
    published,
    start_event,
)

CONTACT_DECIDED = "command_center.contact.decided"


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
        assert (await off.get("/test-ui")).status_code == 404
        assert (await off.get("/test-ui/api/workflows")).status_code == 404


async def test_the_page_is_served(screen: httpx.AsyncClient) -> None:
    response = await screen.get("/test-ui")
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/html")
    assert "Active workflow" in response.text


async def test_the_apis_need_the_service_token(db: AsyncConnection) -> None:  # noqa: F811
    async with build_client(db, test_ui_enabled=True, service_token="s3cret") as c:
        assert (await c.get("/test-ui")).status_code == 200, "the page itself holds no secret"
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
    assert steps["S01"] == "done"
    assert body["step_instances"] == [], "no step is saved until the controller starts one"
    assert steps["S21"] == "in_progress", "the contact has to be approved"
    assert steps["S05"] == "waiting", "it waits for the contact approval and the launch"
    assert body["facts"]["contact_approved"] is False
    assert "salesforce.opportunity.secure_voc" in body["events_seen"]


async def test_it_lists_the_event_that_would_move_it_on_with_the_status_that_does_it(
    screen: httpx.AsyncClient,
) -> None:
    body = await detail(screen, await begin(screen))
    offers = [e for e in body["expected_events"] if e["event_type"] == CONTACT_DECIDED]
    assert [(o["status"], o["for_steps"]) for o in offers] == [("approved", ["S21"])], (
        "only 'approved' meets the need; 'rejected' would not"
    )
    assert "decision: contact_approval = approved" in offers[0]["for_needs"]
    assert "salesforce.opportunity.secure_voc" not in {
        e["event_type"] for e in body["expected_events"]
    }, "a start event is never offered for an onboarding that exists"


async def test_firing_the_offered_event_moves_the_onboarding_on(screen: httpx.AsyncClient) -> None:
    onboarding = await begin(screen)
    fired = await post(
        screen,
        event(CONTACT_DECIDED, {"onboarding_id": onboarding}, status="approved", actor="test-ui"),
    )
    assert fired.status_code == 202, fired.text
    body = await detail(screen, onboarding)
    assert states(body)["S21"] == "done"
    assert body["facts"]["contact_approved"] is True
    assert [(d["kind"], d["outcome"], d["decided_by"]) for d in body["decisions"]] == [
        ("contact_approval", "approved", "test-ui")
    ]
    assert CONTACT_DECIDED in body["events_seen"]
    assert not [e for e in body["expected_events"] if e["event_type"] == CONTACT_DECIDED]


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
    assert len(types) == 32
    assert types[CONTACT_DECIDED]["statuses"] == ["approved", "rejected"]
    assert types[CONTACT_DECIDED]["actions"] == ["record_decision"]
    assert types["salesforce.opportunity.secure_voc"]["actions"][:2] == [
        "create_tenant",
        "create_onboarding",
    ]


async def test_it_offers_the_events_that_may_write_the_values_a_step_needs(
    screen: httpx.AsyncClient,
) -> None:
    body = await detail(screen, await begin(screen))
    assert states(body)["S02"] == "in_progress"
    lookups = [e for e in body["expected_events"] if e["event_type"] == "adapters.lookup.responded"]
    assert sorted(e["status"] for e in lookups) == ["error", "found", "not_found"]
    assert all(e["sends_values"] and e["for_steps"] == ["S02"] for e in lookups)
    pricing = [
        e for e in body["expected_events"] if e["event_type"] == "salesforce.pricing.approved"
    ]
    assert [e["for_needs"] for e in pricing] == [["value: pricing_approved"]]
    assert not body["unservable"] or all("pricing" not in u["need"] for u in body["unservable"])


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
