"""SLA rules through the Configurator: a reminder or an expiry on a step, with no code change.

An author makes a draft, puts a rule on a step, the draft validates, and the rule is read back. A
published version cannot be changed. Everything runs in a transaction that is rolled back.
"""

from __future__ import annotations

from typing import Any

import httpx
from sqlalchemy.ext.asyncio import AsyncConnection

from app import sla_rules
from tests.integration.test_evaluation import (  # noqa: F401  (fixtures)
    client,
    db,
    one,
    published,
    rows,
)

TASK = {"kind": "task", "queue": "onboarding_specialist", "title": "Follow up"}


async def draft_step(client: httpx.AsyncClient, code: str) -> tuple[str, str]:  # noqa: F811
    """(the draft version's id, the id of one of its steps)."""
    made = await client.post("/configurator/workflows/provider_solutions/draft")
    assert made.status_code == 200, made.text
    version_id = made.json()["version_id"]
    steps = (await client.get(f"/configurator/versions/{version_id}")).json()["steps"]
    return version_id, next(s["id"] for s in steps if s["code"] == code)


def rule_body(**over: Any) -> dict[str, Any]:
    body: dict[str, Any] = {
        "reminder": {"after": "2 days", "calendar": "mckesson_business", "respond": TASK},
        "expiry": {"after": "5 days", "respond": TASK},
    }
    return {**body, **over}


async def test_a_rule_is_put_on_a_step_validates_and_reads_back(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
) -> None:
    version, step = await draft_step(client, "S06")
    put = await client.put(f"/configurator/steps/{step}/sla-rules/late", json=rule_body())
    assert put.status_code == 200, put.text
    got = (await client.get(f"/configurator/steps/{step}/sla-rules")).json()
    assert list(got) == ["late"]
    assert sla_rules.SlaRule.model_validate(got["late"]) == sla_rules.SlaRule.model_validate(
        rule_body()
    )
    # the controller accepts what the Configurator made
    checked = (await client.post(f"/configurator/versions/{version}/validate")).json()
    assert checked == {"valid": True, "problems": []}
    # and its event types are registered, so the events can arrive
    registered = await rows(
        db,
        "SELECT event_type FROM config.event_definition "
        "WHERE event_type LIKE 'workflow.timer.s06_late.%' ORDER BY event_type",
    )
    assert registered == [
        ("workflow.timer.s06_late.expiry_due",),
        ("workflow.timer.s06_late.reminder_due",),
    ]
    # it is in the snapshot the controller will read
    snap = await client.get(f"/configurator/versions/{version}")
    s06 = next(s for s in snap.json()["steps"] if s["code"] == "S06")
    assert [a["params"].get("part") for a in s06["actions"] if a["params"].get("rule")] == [
        "reminder_schedule",
        "reminder_response",
        "expiry_schedule",
        "expiry_response",
    ]


async def test_putting_a_rule_again_replaces_it_and_delete_removes_it(
    client: httpx.AsyncClient,  # noqa: F811
) -> None:
    _, step = await draft_step(client, "S06")
    url = f"/configurator/steps/{step}/sla-rules/late"
    assert (await client.put(url, json=rule_body())).status_code == 200
    only_expiry = rule_body(reminder=None)
    assert (await client.put(url, json=only_expiry)).status_code == 200
    got = (await client.get(f"/configurator/steps/{step}/sla-rules")).json()["late"]
    assert "reminder" not in got and got["expiry"]["after"] == "5 days"
    assert (await client.delete(url)).status_code == 200
    assert (await client.get(f"/configurator/steps/{step}/sla-rules")).json() == {}
    assert (await client.delete(url)).status_code == 404


async def test_the_invitation_rule_of_s05_reads_back_as_a_rule(
    client: httpx.AsyncClient,  # noqa: F811
) -> None:
    _, step = await draft_step(client, "S05")
    got = (await client.get(f"/configurator/steps/{step}/sla-rules")).json()
    assert list(got) == ["invitation"]
    rule = sla_rules.SlaRule.model_validate(got["invitation"])
    assert rule.start_event == "okta.invitation.sent"
    assert rule.reminder is not None and rule.reminder.after == "48 hours"
    assert rule.expiry is not None and rule.expiry.counts_from == "reminder"
    assert rule.expiry.after == "72 hours"


async def test_a_rule_that_names_something_that_does_not_exist_is_refused(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
) -> None:
    _, step = await draft_step(client, "S06")
    url = f"/configurator/steps/{step}/sla-rules/late"
    wrong_queue = rule_body(reminder={"after": "1 day", "respond": {**TASK, "queue": "nope"}})
    refused = await client.put(url, json=wrong_queue)
    assert refused.status_code == 422 and "queue" in refused.text
    wrong_calendar = rule_body(reminder={"after": "1 day", "calendar": "nope", "respond": TASK})
    assert (await client.put(url, json=wrong_calendar)).status_code == 422
    nothing = await client.put(url, json={})
    assert nothing.status_code == 422
    assert (await client.get(f"/configurator/steps/{step}/sla-rules")).json() == {}
    assert (
        await one(
            db, "SELECT count(*) FROM config.event_definition WHERE event_type LIKE '%s06_late%'"
        )
        == 0
    )


async def test_a_published_version_and_an_unknown_step_are_refused(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
) -> None:
    step = await one(
        db,
        "SELECT s.uid FROM config.workflow_step s JOIN config.workflow_version v "
        "ON v.uid = s.workflow_version_uid WHERE v.status = 'published' LIMIT 1",
    )
    url = f"/configurator/steps/{step}/sla-rules/late"
    assert (await client.put(url, json=rule_body())).status_code == 409
    assert (await client.delete(url)).status_code == 409
    unknown = "/configurator/steps/00000000-0000-0000-0000-00000000dead/sla-rules/late"
    assert (await client.put(unknown, json=rule_body())).status_code == 404
    assert (
        await client.get("/configurator/steps/00000000-0000-0000-0000-00000000dead/sla-rules")
    ).status_code == 404
    assert (
        await client.put(f"/configurator/steps/{step}/sla-rules/Bad-Name", json=rule_body())
    ).status_code == 422
