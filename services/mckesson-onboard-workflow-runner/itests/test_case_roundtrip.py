"""MPL-1064 / MPL-1078 acceptance: every Step 1 field written and read back.

Each test writes once through the door a staff member uses (``POST /cases/{id}/actions``), or the
event the Step 1 screen causes (the start event, ``hibcc.hin.issued``, the resend route), and reads
the value back through ``GET /cases/{id}/view`` (``detail``) as the Team Lead.

Task answers are written by the shared test client (a super-tenant member holding every task code),
as ``test_case_actions.test_answer_task_is_the_same_as_approve`` does: a task of the Sales or the
Team Lead role is open to it. Workflow v2 (``itests/db/v2``), the controller, the executor and the
simulated adapters in one rolled-back transaction, as ``test_case_detail`` does.
"""

from __future__ import annotations

from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import httpx
import pytest
from sqlalchemy.ext.asyncio import AsyncConnection

from itests.helpers import (  # noqa: F401  (fixtures)
    EMAIL,
    TEST_ACTOR,
    build_client,
    client,
    db,
    event,
    post,
    settle,
)
from itests.test_case_actions import act
from itests.test_case_actions import person as lead_client
from itests.test_case_detail import detail
from itests.test_outbox_resend_wake import _app, _case_of, _status
from itests.test_review_ac12 import begin
from itests.test_task_visibility import ONBOARDING_LEAD, owning_tenant
from itests.test_tenant_scope import _dead_letter
from itests.test_workflow_v2 import (
    ASSIGN,
    MANDATORY,
    OWNER,
    SALES_REVIEW,
    SPECIALISTS,
    bring_back_specialists,
    hibcc_has_a_hin,  # noqa: F401  (fixture)
    hibcc_has_no_hin,  # noqa: F401  (fixture)
    task_id,
    to_review,
)

# what "Mandatory fields are missing" answered ``corrected`` records (test_workflow_v2)
CORRECTED = {
    "legal_name": "Patel Ophthalmology",
    "address": {"city": "Austin", "state": "TX"},
    "primary_contact_email": EMAIL,
    "specialty": "ophthalmology",
    "location_count": 3,
}


async def as_lead(db: AsyncConnection, case: str) -> dict[str, Any]:  # noqa: F811
    """The case's ``detail``, read by the Team Lead of the tenant that works it."""
    async with lead_client(db, ONBOARDING_LEAD, await owning_tenant(db, case)) as lead:
        return await detail(lead, case)


async def answer_task(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
    case: str,
    title_start: str,
    answer: str,
    **body: Any,
) -> None:
    """Answer the one open task of the case whose title starts so, through the case action door."""
    task = await task_id(db, case, title_start)
    done = await act(client, case, "answer_task", task_id=task, answer=answer, **body)
    assert done.status_code == 200, done.text


@pytest.mark.usefixtures("hibcc_has_a_hin")
async def test_status_roundtrip(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
) -> None:
    case = await to_review(client, db, "rt-status-1")
    async with lead_client(db, ONBOARDING_LEAD, await owning_tenant(db, case)) as lead:
        held = await act(lead, case, "hold", reason="awaiting_customer", note="called twice")
        assert held.status_code == 200, held.text
        await settle(db, case)
        found = await detail(lead, case)
        assert (found["status"], found["status_reason"], found["status_note"]) == (
            "on_hold",
            "awaiting_customer",
            "called twice",
        )

        resumed = await act(lead, case, "resume")
        assert resumed.status_code == 200, resumed.text
        await settle(db, case)
        found = await detail(lead, case)
        # the reason and the note belong to the hold: an active case carries neither
        assert (found["status"], found["status_reason"], found["status_note"]) == (
            "active",
            None,
            None,
        )

        cancelled = await act(lead, case, "cancel", reason="not_eligible", note="out of area")
        assert cancelled.status_code == 200, cancelled.text
        await settle(db, case)
        found = await detail(lead, case)
        assert (found["status"], found["status_reason"], found["status_note"]) == (
            "cancelled",
            "not_eligible",
            "out of area",
        )


@pytest.mark.usefixtures("hibcc_has_a_hin")
async def test_override_reason_roundtrip(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
) -> None:
    case = await begin(client, "rt-override-1", without=("specialty",))
    await settle(db, case)
    await answer_task(client, db, case, MANDATORY, "override", note="the customer has none")
    await settle(db, case)
    notes = (await as_lead(db, case))["notes"]
    assert notes, "the override's note is returned"
    newest = notes[0]
    assert newest["title"].startswith(MANDATORY)
    assert (newest["outcome"], newest["note"]) == ("override", "the customer has none")
    assert newest["by"] == TEST_ACTOR, "the person who answered, as a user uid"


@pytest.mark.usefixtures("hibcc_has_a_hin")
async def test_missing_fields_and_readiness_roundtrip(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
) -> None:
    case = await begin(client, "rt-missing-1", without=("specialty",))
    await settle(db, case)
    found = await as_lead(db, case)
    assert (found["readiness"], found["missing_fields"]) == ("missing_fields", ["specialty"])

    await answer_task(client, db, case, MANDATORY, "corrected", values=CORRECTED)
    await settle(db, case)
    found = await as_lead(db, case)
    # corrected (not overridden): the field has a value, the lookups ran and all answered
    assert (found["readiness"], found["missing_fields"]) == ("ready", [])


async def test_not_enriched_roundtrip(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
) -> None:
    """A name containing ``[outage]`` makes LexisNexis and HIBCC (simulated) fail twice."""
    case = await begin(client, "rt-enrich-1", legal_name="Patel [outage]")
    await settle(db, case)
    found = await as_lead(db, case)
    assert found["readiness"] == "not_enriched"
    by_source = {lk["source"]: lk for lk in found["lookups"]}
    for source in ("lexisnexis", "hibcc"):
        assert by_source[source] == {
            "source": source,
            "answered": False,
            "not_enriched": True,
            "matched": None,
        }
    assert by_source["npi"]["answered"] is True and by_source["npi"]["not_enriched"] is False


async def test_hin_roundtrip(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
    hibcc_has_no_hin: None,  # noqa: F811
) -> None:
    case = await begin(client, "rt-hin-1")
    await settle(db, case)
    assert (await as_lead(db, case))["hin"] is None
    issued = event("hibcc.hin.issued", {"onboarding_id": case}, identifiers={"hin": "HIN-0001"})
    assert (await post(client, issued)).status_code == 202
    await settle(db, case)
    assert (await as_lead(db, case))["hin"] == "HIN-0001"


@pytest.mark.usefixtures("hibcc_has_a_hin")
async def test_released_roundtrip(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
) -> None:
    case = await to_review(client, db, "rt-release-1")
    assert (await as_lead(db, case))["released"] is False
    await answer_task(client, db, case, SALES_REVIEW, "release")
    await settle(db, case)
    assert (await as_lead(db, case))["released"] is True


@pytest.mark.usefixtures("hibcc_has_a_hin")
async def test_owner_roundtrip(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
) -> None:
    """The manual path of "Assign the case" (as ``test_workflow_v2`` walks it): nobody holds the
    Onboarding Specialist role at the release, so the system picks no owner and the Team Lead's
    task asks for one. OWNER is brought back before the Team Lead names him."""
    await db.exec_driver_sql(
        f"UPDATE onboard.\"user\" SET status = 'disabled' WHERE uid IN ({SPECIALISTS})"
    )
    case = await to_review(client, db, "rt-owner-1")
    await answer_task(client, db, case, SALES_REVIEW, "release")
    await settle(db, case)
    assert (await as_lead(db, case))["owner_user_uid"] is None
    await bring_back_specialists(db)
    await answer_task(client, db, case, ASSIGN, "assign", owner_user_uid=OWNER)
    assert (await as_lead(db, case))["owner_user_uid"] == OWNER


async def test_resend_roundtrip(
    db: AsyncConnection,  # noqa: F811
) -> None:
    """A dead-lettered action of a Step 1 case, resent: the row is pending again and the case is
    woken (a Temporal client stands in; no Temporal-mode itest harness exists, so the wake is
    asserted on its mock, as ``test_outbox_resend_wake`` does)."""
    async with build_client(db) as api:
        case = await begin(api, "rt-resend-1")
        await settle(db, case)
        action = await _dead_letter(db, case)
        _app(api).state.temporal_client = MagicMock()
        _app(api).state.session_factory = MagicMock()  # no lifespan runs under ASGITransport
        _app(api).state.temporal_settings = MagicMock()
        with (
            patch("app.temporal.wake.wake_case", new=AsyncMock()) as wake,
            patch("app.temporal.wake.load_labels", new=AsyncMock(return_value=None)),
        ):
            resent = await api.post(f"/outbox/{action}/retry")
        assert resent.status_code == 200, resent.text
        assert await _status(db, action) == "pending"
        wake.assert_awaited_once()
        assert wake.await_args is not None
        assert wake.await_args.args[2] == await _case_of(db, action) == case
        # the case is still readable as it was (the resend changes no Step 1 field)
        assert (await as_lead(db, case))["status"] == "active"
