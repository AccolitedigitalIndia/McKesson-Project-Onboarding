"""MPL-1078: the full case view returns what Step 1 produced (``detail``).

Workflow v2 (``itests/db/v2``), the controller, the executor and the simulated adapters in one
rolled-back transaction, as ``test_review_ac12`` does. The shared test client is a super-tenant
member: it gets the full mode.
"""

from __future__ import annotations

import json
from typing import Any

import httpx
import pytest
from sqlalchemy.ext.asyncio import AsyncConnection

from app.case_detail import SOURCES
from itests.helpers import EMAIL, client, db, event, post, settle  # noqa: F401  (fixtures)
from itests.test_case_actions import act
from itests.test_case_actions import person as lead_client
from itests.test_case_views import person as department_person
from itests.test_case_views import seeded
from itests.test_review_ac12 import begin
from itests.test_task_visibility import (
    CREDIT_SPECIALIST,
    ONBOARDING_LEAD,
    own,
    owning_tenant,
)
from itests.test_tasks import make_task
from itests.test_workflow_v2 import (
    MANDATORY,
    SALES_REVIEW,
    answer,
    hibcc_has_a_hin,  # noqa: F401  (fixture)
    hibcc_has_no_hin,  # noqa: F401  (fixture)
    released,
    rows,
    to_review,
)

OWNER = "00000000-0000-0000-0002-000000000101"  # the test Onboarding Specialist


async def detail(client: httpx.AsyncClient, case: str) -> dict[str, Any]:  # noqa: F811
    response = await client.get(f"/cases/{case}/view")
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["mode"] == "full"
    assert body["detail"] is not None
    return dict(body["detail"])


@pytest.mark.usefixtures("hibcc_has_a_hin")
async def test_the_detail_shows_status_owner_and_released(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
) -> None:
    review = await to_review(client, db, "1078-detail-1a")
    found = await detail(client, review)
    assert found["status"] == "active"
    assert found["released"] is False

    case = await released(client, db, "1078-detail-1")
    await own(db, case, OWNER)
    found = await detail(client, case)
    assert found["status"] == "active"
    assert found["owner_user_uid"] == OWNER
    assert found["released"] is True
    assert found["status_reason"] is None and found["status_note"] is None


@pytest.mark.usefixtures("hibcc_has_a_hin")
async def test_the_detail_shows_readiness_missing_and_not_enriched(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
) -> None:
    # complete data: every lookup answered and knows the customer
    complete = await begin(client, "1078-ready-1")
    await settle(db, complete)
    found = await detail(client, complete)
    assert found["readiness"] == "ready"
    assert found["missing_fields"] == []
    assert {(lk["source"], lk["answered"], lk["matched"]) for lk in found["lookups"]} == {
        ("npi", True, True),
        ("hibcc", True, True),
        ("lexisnexis", True, True),
    }

    # a missing mandatory field: the lookups wait for Sales
    missing = await begin(client, "1078-ready-2", without=("specialty",))
    await settle(db, missing)
    found = await detail(client, missing)
    assert found["readiness"] == "missing_fields"
    assert found["missing_fields"] == ["specialty"]
    assert all(not lk["answered"] for lk in found["lookups"])

    # a lookup that does not answer (simulated outage of LexisNexis and HIBCC)
    outage = await begin(client, "1078-ready-3", legal_name="Patel [outage]")
    await settle(db, outage)
    found = await detail(client, outage)
    assert found["readiness"] == "not_enriched"
    by_source = {lk["source"]: lk for lk in found["lookups"]}
    assert by_source["lexisnexis"]["not_enriched"] is True
    assert by_source["hibcc"]["not_enriched"] is True
    assert by_source["npi"] == {
        "source": "npi",
        "answered": True,
        "not_enriched": False,
        "matched": True,
    }


async def test_the_detail_shows_the_hin(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
    hibcc_has_no_hin: None,  # noqa: F811
) -> None:
    case = await begin(client, "1078-hin-1")
    await settle(db, case)
    assert (await detail(client, case))["hin"] is None
    issued = event("hibcc.hin.issued", {"onboarding_id": case}, identifiers={"hin": "HIN-0001"})
    assert (await post(client, issued)).status_code == 202
    await settle(db, case)
    assert (await detail(client, case))["hin"] == "HIN-0001"


@pytest.mark.usefixtures("hibcc_has_a_hin")
async def test_the_detail_shows_override_and_cancel_notes(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
) -> None:
    case = await begin(client, "1078-notes-1", without=("specialty",))
    await settle(db, case)
    done = await answer(client, db, case, MANDATORY, "override", note="the customer has none")
    assert done.status_code == 200, done.text
    await settle(db, case)
    found = await detail(client, case)
    assert found["missing_fields"] == ["specialty"], "overridden, still without a value"
    assert found["readiness"] == "pending", "overridden: the lookups are done but not ready"

    cancelled = await answer(client, db, case, SALES_REVIEW, "cancel", note="customer withdrew")
    assert cancelled.status_code == 200, cancelled.text
    await settle(db, case)
    found = await detail(client, case)
    assert found["status"] == "cancelled"
    assert found["status_note"] == "customer withdrew"
    notes = [(n["outcome"], n["note"]) for n in found["notes"]]
    assert ("override", "the customer has none") in notes
    assert ("cancel", "customer withdrew") in notes
    assert all(n["by"] is None or "@" not in n["by"] for n in found["notes"])


@pytest.mark.usefixtures("hibcc_has_a_hin")
async def test_a_hold_shows_its_reason_and_note(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
) -> None:
    case = await to_review(client, db, "1078-hold-1")
    scope = await owning_tenant(db, case)
    async with lead_client(db, ONBOARDING_LEAD, scope) as lead:
        held = await act(lead, case, "hold", reason="awaiting_customer", note="called twice")
        assert held.status_code == 200, held.text
        await settle(db, case)
        found = await detail(lead, case)
    assert found["status"] == "on_hold"
    assert found["status_reason"] == "awaiting_customer"
    assert found["status_note"] == "called twice"


@pytest.mark.usefixtures("hibcc_has_a_hin")
async def test_a_cancel_not_applied_yet_does_not_lend_its_reason_to_the_hold(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
) -> None:
    """The cancel is accepted (the current decision) but the controller has not applied it: the
    case is still on hold, and the cancel's reason is not shown as the hold's."""
    case = await to_review(client, db, "1078-hold-2")
    scope = await owning_tenant(db, case)
    async with lead_client(db, ONBOARDING_LEAD, scope) as lead:
        held = await act(lead, case, "hold", reason="awaiting_customer")
        assert held.status_code == 200, held.text
        await settle(db, case)
        cancelled = await act(lead, case, "cancel", reason="not_eligible")
        assert cancelled.status_code == 200, cancelled.text
        found = await detail(lead, case)
    assert found["status"] == "on_hold"
    assert found["status_reason"] is None


async def test_a_department_view_has_no_detail(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
) -> None:
    case = await begin(client, "1078-dept-1")
    await seeded(db)
    scope = await owning_tenant(db, case)
    task = await make_task(db, case, event_type=None, role="credit.specialist")
    await db.exec_driver_sql(
        f"UPDATE runtime.task SET for_user_uid = '{CREDIT_SPECIALIST}' WHERE uid = '{task}'"
    )
    async with department_person(db, CREDIT_SPECIALIST, scope) as c:
        response = await c.get(f"/cases/{case}/view")
    assert response.status_code == 200, response.text
    assert response.json()["mode"] == "department"
    assert response.json()["detail"] is None


@pytest.mark.usefixtures("hibcc_has_a_hin")
async def test_the_detail_never_carries_a_lookup_payload_or_an_email(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
) -> None:
    """Review Focus 3: the lookup results are there (with a HIN and a mismatch), and the contact
    email is a value of the case; none of their text values is in the response."""
    case = await begin(client, "1078-leak-1")
    await settle(db, case)
    results = await rows(
        db,
        "SELECT v.value_json FROM runtime.onboarding_case_value v "
        "JOIN config.data_field f ON f.uid = v.data_field_uid "
        f"WHERE v.onboarding_case_uid = '{case}' AND v.is_current "
        "AND f.field_key IN ('lexisnexis_result', 'hibcc_result', 'npi_result')",
    )
    assert len(results) == 3, results

    def strings(value: Any) -> list[str]:
        value = json.loads(value) if isinstance(value, str) else value
        if isinstance(value, dict):
            return [s for k, v in value.items() if k != "mismatch" for s in strings(v)]
        if isinstance(value, list):
            return [s for v in value for s in strings(v)]
        return [value] if isinstance(value, str) else []

    secrets = {s for (r,) in results for s in strings(r) if len(s) > 3} | {EMAIL}
    # the HIN is shown on purpose (the customer's number, recorded as an identifier), and the
    # names of the systems are the summary's ``source``: neither is a payload value
    hin = (await detail(client, case))["hin"]
    assert hin is not None
    secrets -= {hin, *SOURCES}
    assert secrets, "the simulated results carry text values (a reference) to look for"
    response = await client.get(f"/cases/{case}/view")
    dumped = json.dumps(response.json()["detail"])
    assert [s for s in secrets if s in dumped] == []
    assert EMAIL not in response.text


@pytest.mark.usefixtures("hibcc_has_a_hin")
async def test_task_list_returns_the_note(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
) -> None:
    case = await begin(client, "1078-tasknote-1", without=("specialty",))
    await settle(db, case)
    done = await answer(client, db, case, MANDATORY, "override", note="the customer has none")
    assert done.status_code == 200, done.text
    listed = (await client.get("/tasks", params={"status": "done", "onboarding_id": case})).json()
    overridden = [t for t in listed if t["title"].startswith(MANDATORY)]
    assert [t["note"] for t in overridden] == ["the customer has none"]
