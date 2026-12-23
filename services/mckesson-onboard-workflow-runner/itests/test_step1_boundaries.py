"""MPL-1067: Step 1 respects Salesforce and records the clock.

The workflow v2 drafts (``itests/db``), the controller and the executor in one rolled-back
transaction, as ``test_case_detail`` does.

* AC1: an edit that arrives before a start event starts nothing.
* AC2: an opportunity field changed after the case started is recorded and shown.
* AC3: a status change shows in the status history of the full view.
* AC4: the handoff block appears once Sales released, with the NAMES of what Step 1 gathered.
* AC6: start, pause, resume and stop of the Step 1 clock are recorded, and the waiting is visible.
"""

from __future__ import annotations

import json
import uuid
from datetime import UTC, datetime
from typing import Any

import httpx
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncSession

from app.repository.step1_clock import PAUSED, RESUMED, Step1Clock
from itests.helpers import (  # noqa: F401  (fixtures)
    EMAIL,
    client,
    db,
    evaluate,
    event,
    one,
    post,
    rows,
    settle,
)
from itests.test_case_actions import act, person
from itests.test_review_ac12 import begin
from itests.test_task_visibility import ONBOARDING_LEAD, owning_tenant
from itests.test_workflow_v2 import SALES_REVIEW, answer, v2_start

EDITED = "salesforce.opportunity.edited"


async def settled(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
    opportunity: str,
    name: str = "Patel Ophthalmology",
) -> str:
    """A case whose Step 1 has run: its start values are written and the lookups are done.
    Two cases in one test need two customer names (the name check refuses a taken one)."""
    body = v2_start(opportunity)
    body["tenant"]["name"] = name
    response = await post(client, body)
    assert response.status_code == 202, response.text
    case = str(response.json()["onboarding_case_uid"])
    await settle(db, case)
    return case


async def release(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
    case: str,
) -> None:
    assert (await answer(client, db, case, SALES_REVIEW, "release")).status_code == 200
    await settle(db, case)


async def view(client: httpx.AsyncClient, case: str) -> dict[str, Any]:  # noqa: F811
    response = await client.get(f"/cases/{case}/view")
    assert response.status_code == 200, response.text
    return dict(response.json()["detail"])


async def clock(db: AsyncConnection, case: str) -> list[tuple[str, str]]:  # noqa: F811
    """The Step 1 clock events of the case, oldest first: (milestone, effect)."""
    return [
        (r[0], r[1])
        for r in await rows(
            db,
            "SELECT m.milestone_key, e.effect FROM runtime.sla_clock_event e "
            "JOIN config.sla_milestone m ON m.uid = e.sla_milestone_uid "
            "JOIN config.sla_clock k ON k.uid = m.clock_uid "
            f"WHERE e.onboarding_case_uid = '{case}' AND k.clock_key = 'step1_time' "
            "ORDER BY e.occurred_at, e.created_at",
        )
    ]


async def test_an_edit_before_the_start_event_starts_nothing(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
) -> None:
    body = event(EDITED, {"opportunity_id": "1067-early-1"}, values={"est_drug_spend": 1})
    response = await post(client, body)
    # refused with 409: the sender tries again once the start event has made the case; nothing of
    # the edit is kept meanwhile
    assert response.status_code == 409, (response.status_code, response.text)
    assert response.json()["error"]["code"] == "onboarding_not_found"
    assert (
        await one(
            db,
            "SELECT count(*) FROM runtime.event_inbox "
            f"WHERE event_type = '{EDITED}' AND dedupe_key = '{body['dedupe_key']}'",
        )
        == 0
    )
    assert (
        await one(
            db, "SELECT count(*) FROM runtime.onboarding_case WHERE opportunity_id = '1067-early-1'"
        )
        == 0
    )
    assert (
        await one(
            db,
            "SELECT count(*) FROM runtime.workflow_step_instance i "
            "JOIN runtime.onboarding_case c ON c.uid = i.onboarding_case_uid "
            "WHERE c.opportunity_id = '1067-early-1'",
        )
        == 0
    )


async def test_an_opportunity_change_is_recorded_and_shown(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
) -> None:
    case = await settled(client, db, "1067-edit-1")
    before = await view(client, case)
    assert before["changes"] == []

    body = event(
        EDITED,
        {"opportunity_id": "1067-edit-1"},
        values={"est_drug_spend": 1500000, "specialty": "cardiology"},
    )
    response = await post(client, body)
    assert response.status_code == 202, response.text

    found = {c["field"]: c for c in (await view(client, case))["changes"]}
    spend = found["est_drug_spend"]
    assert (spend["old_value"], spend["new_value"], spend["version_no"]) == (
        "1250000",
        "1500000",
        2,
    )
    # a code (like text and JSON) shows its name and version, never its value
    assert found["specialty"]["old_value"] is None and found["specialty"]["new_value"] is None
    assert found["specialty"]["version_no"] == 2


async def test_the_same_value_sent_again_is_not_a_change(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
) -> None:
    case = await settled(client, db, "1067-edit-2")
    body = event(EDITED, {"opportunity_id": "1067-edit-2"}, values={"est_drug_spend": 1250000})
    assert (await post(client, body)).status_code == 202
    assert (await view(client, case))["changes"] == []


async def test_an_unknown_field_is_refused_and_nothing_is_kept(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
) -> None:
    case = await settled(client, db, "1067-edit-3")
    body = event(EDITED, {"opportunity_id": "1067-edit-3"}, values={"not_a_field": 1})
    response = await post(client, body)
    assert response.status_code == 422, response.text
    assert (await view(client, case))["changes"] == []


async def test_the_clock_starts_with_step_1_and_stops_at_the_release(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
) -> None:
    case = await settled(client, db, "1067-clock-1")
    assert await clock(db, case) == [("step1_started", "start")]
    running = (await view(client, case))["clock"]
    assert running["state"] == "running" and running["events"][0]["effect"] == "start"

    await release(client, db, case)
    assert await clock(db, case) == [("step1_started", "start"), ("step1_released", "stop")]
    found = await view(client, case)
    assert found["clock"]["state"] == "stopped"
    assert found["clock"]["stopped_at"] is not None


async def test_a_hold_pauses_the_clock_and_the_resume_starts_it_again(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
) -> None:
    case = await begin(client, "1067-clock-3")
    await evaluate(db, case)
    scope = await owning_tenant(db, case)
    async with person(db, ONBOARDING_LEAD, scope) as lead:
        assert (await act(lead, case, "hold", reason="awaiting_customer")).status_code == 200
        await evaluate(db, case)
        assert (await view(lead, case))["clock"]["state"] == "paused"
        assert (await act(lead, case, "resume")).status_code == 200
        await evaluate(db, case)
        again = await view(lead, case)
    assert await clock(db, case) == [
        ("step1_started", "start"),
        ("step1_paused", "pause"),
        ("step1_resumed", "start"),
    ]
    assert again["clock"]["state"] == "running"
    assert again["clock"]["waited_seconds"] >= 0
    steps = [(s["from_status"], s["to_status"]) for s in again["status_history"]]
    assert ("active", "on_hold") in steps and ("on_hold", "active") in steps


async def test_a_second_hold_while_paused_does_not_record_a_second_pause(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
) -> None:
    case = await begin(client, "1067-clock-4")
    await evaluate(db, case)
    scope = await owning_tenant(db, case)
    async with person(db, ONBOARDING_LEAD, scope) as lead:
        assert (await act(lead, case, "hold", reason="awaiting_customer")).status_code == 200
        await evaluate(db, case)
        assert (await act(lead, case, "hold", reason="awaiting_customer")).status_code == 409
    assert [e for e in await clock(db, case) if e[1] == "pause"] == [("step1_paused", "pause")]


async def test_a_clock_event_is_never_put_before_the_latest_one_and_a_repeat_keeps_one(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
) -> None:
    """A pause stamped before the start (two time sources) would be read first and ignored; it is
    moved up to the latest event. The same pause number sent twice keeps one row."""
    case = await begin(client, "1067-clock-order")
    await evaluate(db, case)
    tenant = await one(db, f"SELECT tenant_uid FROM runtime.onboarding_case WHERE uid = '{case}'")
    async with AsyncSession(bind=db, join_transaction_mode="create_savepoint") as session:
        step1 = Step1Clock(session)
        past = datetime(2000, 1, 1, tzinfo=UTC)
        assert await step1.record(uuid.UUID(case), tenant, PAUSED, key="pause:1", at=past)
        assert not await step1.record(uuid.UUID(case), tenant, PAUSED, key="pause:1", at=past)
        # a resume stamped with the same instant as the pause does not tie with it
        assert await step1.record(uuid.UUID(case), tenant, RESUMED, key="resume:1", at=past)
        await session.commit()
    assert [e[0] for e in await clock(db, case)] == [
        "step1_started",
        "step1_paused",
        "step1_resumed",
    ]
    assert (
        await one(
            db,
            "SELECT count(DISTINCT e.occurred_at) = count(*) FROM runtime.sla_clock_event e "
            "JOIN config.sla_milestone m ON m.uid = e.sla_milestone_uid "
            "JOIN config.sla_clock k ON k.uid = m.clock_uid "
            f"WHERE e.onboarding_case_uid = '{case}' AND k.clock_key = 'step1_time'",
        )
        is True
    )
    pause_at = await one(
        db,
        "SELECT e.occurred_at >= s.occurred_at FROM runtime.sla_clock_event e "
        "JOIN runtime.sla_clock_event s ON s.onboarding_case_uid = e.onboarding_case_uid "
        "JOIN config.sla_milestone em ON em.uid = e.sla_milestone_uid "
        "JOIN config.sla_milestone sm ON sm.uid = s.sla_milestone_uid "
        f"WHERE e.onboarding_case_uid = '{case}' "
        "AND em.milestone_key = 'step1_paused' AND sm.milestone_key = 'step1_started'",
    )
    assert pause_at is True


async def test_the_handoff_appears_only_after_the_release(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
) -> None:
    case = await settled(client, db, "1067-hand-1")
    assert (await view(client, case))["handoff"] is None

    await release(client, db, case)
    handoff = (await view(client, case))["handoff"]
    assert handoff["released_at"] is not None
    assert "legal_name" in handoff["fields"] and "specialty" in handoff["fields"]
    assert handoff["accounts"] >= 1
    # names only: no value of any field travels in this block
    assert all(isinstance(f, str) for f in handoff["fields"])
    assert "values" not in handoff


async def test_the_new_blocks_carry_no_email_name_or_address(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
) -> None:
    case = await settled(client, db, "1067-pii-1")
    body = event(
        EDITED,
        {"opportunity_id": "1067-pii-1"},
        values={"legal_name": "Renamed Eye Care LLC", "est_drug_spend": 7},
    )
    assert (await post(client, body)).status_code == 202
    await release(client, db, case)
    detail = await view(client, case)
    blocks = json.dumps({k: detail[k] for k in ("changes", "status_history", "clock", "handoff")})
    assert EMAIL not in blocks
    assert "Renamed Eye Care" not in blocks and "Patel Ophthalmology" not in blocks
    assert {c["field"] for c in detail["changes"]} >= {"legal_name", "est_drug_spend"}


async def test_a_cancel_stops_the_clock_and_a_held_cancel_does_not_resume_it(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
) -> None:
    case = await settled(client, db, "1067-cancel-1")
    scope = await owning_tenant(db, case)
    async with person(db, ONBOARDING_LEAD, scope) as lead:
        assert (await act(lead, case, "hold", reason="awaiting_customer")).status_code == 200
        await evaluate(db, case)
        assert (await act(lead, case, "cancel", reason="not_eligible")).status_code == 200
        await evaluate(db, case)
        found = await view(lead, case)
    assert await clock(db, case) == [
        ("step1_started", "start"),
        ("step1_paused", "pause"),
        ("step1_cancelled", "stop"),
    ]
    assert found["clock"]["state"] == "stopped"


async def test_an_edit_may_not_write_a_system_field(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
) -> None:
    case = await settled(client, db, "1067-edit-4")
    body = event(EDITED, {"opportunity_id": "1067-edit-4"}, values={"npi_failed": True})
    response = await post(client, body)
    assert response.status_code == 422, response.text
    assert (await view(client, case))["changes"] == []
