"""MPL-1083 (AC5, AC6) and flow v2.1 ``s1_mail``: the contact email is checked when Sales releases.

A valid business email that no other user holds: the case is released and Step 2 starts. Otherwise
the release is stopped, Sales sees the reason in a task, and corrects the address (the lookups run
again) or cancels. Workflow v2.1 draft (``itests/db/v2``) with the real user-service and the real
check, as ``test_workflow_v2`` does.
"""

from __future__ import annotations

import json
from typing import Any

import httpx
import pytest
from sqlalchemy.ext.asyncio import AsyncConnection

from itests.helpers import client, db, post, settle  # noqa: F401  (fixtures)
from itests.test_workflow_v2 import (
    SALES_REVIEW,
    answer,
    case_status,
    hibcc_has_a_hin,  # noqa: F401  (fixture)
    open_tasks,
    outbox_calls,
    rows,
    step_status,
    titled,
    v2_start,
)

STOPPED = "Release stopped: the contact email is missing or not valid"

pytestmark = pytest.mark.usefixtures("hibcc_has_a_hin")


async def begin(client: httpx.AsyncClient, opportunity: str, email: str) -> str:  # noqa: F811
    body = v2_start(opportunity)
    body["contact"]["email"] = email
    body["values"]["primary_contact_email"] = email
    response = await post(client, body)
    assert response.status_code == 202, response.text
    return str(response.json()["onboarding_case_uid"])


async def release(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
    opportunity: str,
    email: str,
) -> str:
    case = await begin(client, opportunity, email)
    await settle(db, case)
    assert titled(await open_tasks(db, case), SALES_REVIEW)
    assert (await answer(client, db, case, SALES_REVIEW, "release")).status_code == 200
    await settle(db, case)
    return case


async def check_result(db: AsyncConnection, case: str) -> dict[str, Any]:  # noqa: F811
    found = await rows(
        db,
        "SELECT v.value_json FROM runtime.onboarding_case_value v "
        "JOIN config.data_field f ON f.uid = v.data_field_uid "
        f"WHERE v.onboarding_case_uid = '{case}' AND f.field_key = 'contact_email_check' "
        "AND v.is_current",
    )
    assert found, "the check has not answered"
    raw = found[0][0]
    return json.loads(raw) if isinstance(raw, str) else dict(raw)


async def release_came_earlier(db: AsyncConnection, case: str) -> None:  # noqa: F811
    """The release and its check are a minute older than the correction that follows. A restart
    forgets the events that came before it, and a test runs in one transaction, where now() is one
    instant for every row. (Only these two rows: the others are read by the services.)"""
    await db.exec_driver_sql(
        "UPDATE runtime.event_inbox SET received_at = received_at - interval '1 minute' "
        f"WHERE onboarding_case_uid = '{case}' AND event_type IN "
        "('command_center.case.released', 'adapters.contact_email.checked')"
    )


async def has_check_result(db: AsyncConnection, case: str) -> bool:  # noqa: F811
    try:
        await check_result(db, case)
    except AssertionError:
        return False
    return True


async def stopped_task_context(db: AsyncConnection, case: str) -> dict[str, Any]:  # noqa: F811
    found = await rows(
        db,
        "SELECT context FROM runtime.task "
        f"WHERE onboarding_case_uid = '{case}' AND title LIKE '{STOPPED}%' "
        "AND status IN ('open', 'in_progress')",
    )
    assert len(found) == 1, found
    return json.loads(found[0][0]) if isinstance(found[0][0], str) else dict(found[0][0])


async def test_a_valid_business_email_releases_the_case_and_starts_step_2(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
) -> None:
    case = await release(client, db, "mail-ok-1", "amit.mail-ok-1@patel-ophthalmology.com")
    assert await check_result(db, case) == {"status": "valid"}
    assert await step_status(db, case) == {"S01": "done", "S02": "started"}
    assert not titled(await open_tasks(db, case), STOPPED)
    calls = await outbox_calls(db, case)
    assert calls.index("contact_email.check") < calls.index("invite_user"), "checked, then invited"


async def test_a_free_email_provider_stops_the_release_and_sales_sees_why(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
) -> None:
    case = await release(client, db, "mail-free-1", "jane.mail-free-1@gmail.com")
    result = await check_result(db, case)
    assert result["status"] == "free_domain" and "free email provider" in result["reason"]
    assert await step_status(db, case) == {"S01": "started"}, "Step 2 did not start"
    assert "invite_user" not in await outbox_calls(db, case), "no invitation before the release"
    tasks = await open_tasks(db, case)
    [title] = titled(tasks, STOPPED)
    assert tasks[title] == "bd.sales_ae"
    assert (await stopped_task_context(db, case))["Email check"] == result
    assert not titled(tasks, SALES_REVIEW), "the review is not asked again: the reason is"


async def test_an_address_another_account_holds_is_a_duplicate(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
) -> None:
    """The same contact at a second customer: the address already has an account."""
    email = "dup.mail-dup@patel-ophthalmology.com"
    first = await release(client, db, "mail-dup-1", email)
    assert await check_result(db, first) == {"status": "valid"}, "alone, it is the case's own"
    second = await release(client, db, "mail-dup-2", email)
    result = await check_result(db, second)
    assert result["status"] == "duplicate" and "already" in result["reason"]
    assert titled(await open_tasks(db, second), STOPPED)
    assert await step_status(db, second) == {"S01": "started"}


async def test_correcting_the_email_runs_step_1_again_and_the_next_release_passes(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
) -> None:
    case = await release(client, db, "mail-fix-1", "jane.mail-fix-1@gmail.com")
    assert titled(await open_tasks(db, case), STOPPED)
    await release_came_earlier(db, case)
    fixed = await answer(
        client,
        db,
        case,
        STOPPED,
        "corrected",
        values={"primary_contact_email": "jane.mail-fix-1@patel-ophthalmology.com"},
    )
    assert fixed.status_code == 200, fixed.text
    await settle(db, case)
    tasks = await open_tasks(db, case)
    assert not titled(tasks, STOPPED), "the stopped release is gone"
    assert titled(tasks, SALES_REVIEW), "back to the Sales review"
    assert not await has_check_result(db, case), "the old answer is cleared"
    assert (await answer(client, db, case, SALES_REVIEW, "release")).status_code == 200
    await settle(db, case)
    assert await check_result(db, case) == {"status": "valid"}
    assert await step_status(db, case) == {"S01": "done", "S02": "started"}


async def test_cancelling_from_the_stopped_release_ends_the_case(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
) -> None:
    case = await release(client, db, "mail-cancel-1", "jane.mail-cancel-1@yahoo.com")
    done = await answer(
        client, db, case, STOPPED, "cancel", note="the customer has no business email"
    )
    assert done.status_code == 200, done.text
    await settle(db, case)
    assert await case_status(db, case) == "cancelled"
    assert await open_tasks(db, case) == {}


async def test_the_check_runs_on_the_rule_version_the_workflow_version_pins(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
) -> None:
    """MPL-1083 AC7: the case's workflow version pins an approved contact_email rule version, and
    the stopped release names that version."""
    case = await release(client, db, "mail-pin-1", "jane.mail-pin-1@gmail.com")
    pinned = await rows(
        db,
        "SELECT rv.version_no, rv.status FROM runtime.onboarding_case c "
        "JOIN config.workflow_version_rule p ON p.workflow_version_uid = c.workflow_version_uid "
        "JOIN config.rule r ON r.uid = p.rule_uid AND r.rule_key = 'contact_email' "
        f"JOIN config.rule_version rv ON rv.uid = p.rule_version_uid WHERE c.uid = '{case}'",
    )
    assert pinned == [(1, "approved")]
    assert (await check_result(db, case))["rule"] == "contact_email_v1"
    snapshot = await rows(
        db,
        "SELECT v.definition_snapshot->'rule_versions' FROM runtime.onboarding_case c "
        f"JOIN config.workflow_version v ON v.uid = c.workflow_version_uid WHERE c.uid = '{case}'",
    )
    versions = json.loads(snapshot[0][0]) if isinstance(snapshot[0][0], str) else snapshot[0][0]
    assert [(r["rule"], r["version"]) for r in versions] == [("contact_email", 1)]
