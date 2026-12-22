"""MPL-1061 acceptance, AC2 to AC5: the case, the existing customer, the duplicate, the early event."""
# ruff: noqa: E501

from __future__ import annotations

import httpx
from sqlalchemy.ext.asyncio import AsyncConnection

from itests.helpers import EVENT_TOKEN, build_client, event, post, start_and_settle, start_event
from itests.test_event_api import one


async def test_ac2_case_keeps_its_workflow_version(
    client: httpx.AsyncClient, db: AsyncConnection
) -> None:
    body = await start_and_settle(client, db, "006-ac2-1")
    case = body["onboarding_case_uid"]
    sql = f"SELECT workflow_version_uid::text FROM runtime.onboarding_case WHERE uid = '{case}'"
    pinned = await one(db, sql)
    edited = event(
        "salesforce.opportunity.edited",
        {"opportunity_id": "006-ac2-1"},
        values={"specialty": "retina"},
    )
    assert (await post(client, edited)).status_code == 202
    assert await one(db, sql) == pinned, "later events do not move the case to another version"


async def test_ac3_existing_customer_gets_no_case(
    client: httpx.AsyncClient, db: AsyncConnection
) -> None:
    first = await start_and_settle(client, db, "006-ac3-1")
    again = await post(client, start_event("006-ac3-1"))  # a new dedupe key
    assert again.status_code == 202
    assert again.json()["status"] == "ignored" and again.json()["reason"] == "existing_customer"
    assert again.json()["onboarding_case_uid"] is None
    count = "SELECT count(*) FROM runtime.onboarding_case WHERE opportunity_id = '006-ac3-1'"
    assert await one(db, count) == 1
    row = await one(
        db,
        f"SELECT status || '|' || last_error FROM runtime.event_inbox WHERE uid = '{again.json()['inbox_uid']}'",
    )
    assert row == "ignored|existing_customer"
    assert first["onboarding_case_uid"] not in again.text, "the existing case is never named"


async def test_ac4_duplicate_event_is_ignored(
    client: httpx.AsyncClient, db: AsyncConnection
) -> None:
    body = start_event("006-ac4-1")
    assert (await post(client, body)).status_code == 202
    replay = await post(client, body)
    assert replay.status_code == 200 and replay.json()["status"] == "duplicate"
    # an ignored event replayed with the same key stays a duplicate: no second case, no second row
    second = start_event("006-ac4-1")
    assert (await post(client, second)).json()["status"] == "ignored"
    replay = await post(client, second)
    assert replay.status_code == 200 and replay.json()["status"] == "duplicate"
    assert (
        await one(
            db, "SELECT count(*) FROM runtime.onboarding_case WHERE opportunity_id = '006-ac4-1'"
        )
        == 1
    )


async def test_ac5_event_before_secure_voc_creates_no_case(
    client: httpx.AsyncClient, db: AsyncConnection
) -> None:
    early = event(
        "salesforce.opportunity.edited", {"opportunity_id": "006-ac5-1"}, values={"specialty": "x"}
    )
    response = await post(client, early)
    assert response.status_code in (202, 409), response.text
    assert response.json().get("onboarding_case_uid") is None
    assert (
        await one(
            db, "SELECT count(*) FROM runtime.onboarding_case WHERE opportunity_id = '006-ac5-1'"
        )
        == 0
    )


async def test_a_scoped_caller_never_learns_another_tenants_case(db: AsyncConnection) -> None:
    async with build_client(db) as staff:
        first = await start_and_settle(staff, db, "006-ac3-2")
    # a person of another tenant sends the same opportunity: no body names the existing case
    other = "00000000-0000-0000-0000-000000020001"
    async with build_client(db, scope=other) as scoped:
        response = await post(scoped, start_event("006-ac3-2"))
    assert first["onboarding_case_uid"] not in response.text
    assert EVENT_TOKEN not in response.text
