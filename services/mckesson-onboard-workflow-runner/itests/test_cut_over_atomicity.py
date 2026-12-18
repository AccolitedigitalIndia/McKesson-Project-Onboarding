"""The cut-over keeps the start atomic and stops a failed setup (MPL-1061).

Intake keeps the inbox row only when every intake action succeeded; the tenant and the case are
made by their services (committed on their own, idempotent), so a retry finds them. The records
of S01 (user, accounts, values, ids) are separate, idempotent operations: a failed one stops the
case in S01 (S02 never starts), staff get a task, and a restart completes it once the cause is
gone.

Uses the fixtures of ``test_event_api``: a published workflow, each test in a rolled-back savepoint.
"""

from __future__ import annotations

from typing import Any

import httpx
import pytest
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine

from app.callers import EVENT_SOURCE
from app.errors import ApiError
from app.runtime.actions.onboarding import CreateOnboarding
from app.runtime.actions.tenant import CreateTenant
from itests.helpers import (
    build_client,
    committed_change,
    event,
    post,
    post_and_settle,
    settle,
    start_event,
    step_status,
)
from itests.test_accounts import NORTH, PARENT, with_accounts
from itests.test_evaluation import rows
from itests.test_event_api import one
from itests.test_workflow_v2 import (  # noqa: F401  (hibcc_has_a_hin is a fixture)
    SALES_REVIEW,
    answer,
    hibcc_has_a_hin,
    open_tasks,
    titled,
    v2_start,
)

STORES = {
    "tenants": "SELECT count(*) FROM onboard.tenant",
    "cases": "SELECT count(*) FROM runtime.onboarding_case",
    "inbox": "SELECT count(*) FROM runtime.event_inbox",
    "users": 'SELECT count(*) FROM onboard."user"',
}


async def stored(db: AsyncConnection) -> dict[str, int]:  # noqa: F811
    return {name: await one(db, sql) for name, sql in STORES.items()}


@pytest.mark.parametrize("action", [CreateTenant, CreateOnboarding])
async def test_failure_in_each_intake_action_keeps_no_inbox_row_and_the_retry_completes(
    action: type[Any],
    monkeypatch: pytest.MonkeyPatch,
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
) -> None:
    """The action does its work and then fails: the inbox row is not kept, so the sender's retry is
    a fresh event. The tenant and the case were made by their services, which commit on their own;
    the retry finds them (the routes are idempotent) and makes no second one."""
    real = action.execute

    async def work_then_fail(self: Any, ctx: Any) -> None:
        await real(self, ctx)
        raise ApiError(409, "injected", "an injected failure")

    body = start_event("006-atomic-1")
    before = await stored(db)
    with monkeypatch.context() as patch:
        patch.setattr(action, "execute", work_then_fail)
        response = await post(client, body)
    assert response.status_code == 409, response.text
    assert await one(db, "SELECT count(*) FROM runtime.event_inbox") == before["inbox"]
    assert (
        await one(
            db,
            f"SELECT count(*) FROM runtime.event_inbox WHERE dedupe_key = '{body['dedupe_key']}'",
        )
        == 0
    )
    after_failure = await stored(db)
    assert after_failure["tenants"] <= before["tenants"] + 1
    assert after_failure["cases"] <= before["cases"] + 1
    retry = await post(client, body)
    assert retry.status_code == 202, retry.text
    assert retry.json()["started"] is True, "the retry starts the onboarding, it is not 'ignored'"
    after_retry = await stored(db)
    assert after_retry["tenants"] == before["tenants"] + 1, "one tenant, however many tries"
    assert after_retry["cases"] == before["cases"] + 1, "one case, however many tries"
    assert after_retry["inbox"] == before["inbox"] + 1


async def started_with_a_taken_site_id(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
) -> str:
    """A start whose S01 ``create_account`` fails for good: another onboarding holds the site id."""
    await post_and_settle(client, db, with_accounts("006-atomic-a", [PARENT, NORTH]))
    other = {"name": "Another Clinic", "salesforce_account_id": "001-ANOTHER-ATOMIC"}
    body = v2_start("006-atomic-b")
    body["accounts"] = [{"key": "parent", "name": "Another Clinic"}, NORTH]
    body["tenant"] = other
    # another contact: the same address at a second customer would stop its release (a duplicate)
    body["contact"] = {**body["contact"], "email": "second.contact@example.com"}
    body["values"] = {**body["values"], "primary_contact_email": "second.contact@example.com"}
    second = await post_and_settle(client, db, body)
    return str(second["onboarding_case_uid"])


async def test_failed_creation_stops_the_case_in_s01(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
) -> None:
    case = await started_with_a_taken_site_id(client, db)
    status = await step_status(db, case)
    assert status.get("S01") == "started" and "S02" not in status, status
    tasks = await rows(
        db,
        "SELECT title, status FROM runtime.task "
        f"WHERE onboarding_case_uid = '{case}' ORDER BY title",
    )
    assert ("Onboarding setup failed: onboard.create_account", "open") in tasks
    # the siblings' work stays: the contact's user and the start values
    assert (
        await one(
            db,
            "SELECT count(*) FROM onboard.user_tenant ut JOIN runtime.onboarding_case c "
            f"ON c.tenant_uid = ut.tenant_uid WHERE c.uid = '{case}'",
        )
        == 1
    )
    assert (
        await one(
            db,
            "SELECT count(*) FROM runtime.onboarding_case_value "
            f"WHERE onboarding_case_uid = '{case}' AND source = 'sales'",
        )
        > 0
    )


async def test_replay_completes_s01_and_s02_starts(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
    published: AsyncEngine,
    hibcc_has_a_hin: None,  # noqa: F811
) -> None:
    case = await started_with_a_taken_site_id(client, db)
    # the cause is gone: the first onboarding lets the site id go
    async with committed_change(  # case-service reads the database on its own connection
        published,
        "DELETE FROM runtime.external_ref WHERE system = 'salesforce' "
        "AND external_id = '001NORTH' AND onboarding_case_uid <> '" + case + "'",
        "SELECT 1",
    ):
        pass
    restart = event("onboard.setup.restarted", {"onboarding_id": case})
    assert (await post(client, restart)).status_code == 202
    await settle(db, case)
    # S01's setup is whole again; the case waits for Sales, whose release ends S01 and starts S02
    assert titled(await open_tasks(db, case), SALES_REVIEW)
    assert (await answer(client, db, case, SALES_REVIEW, "release")).status_code == 200
    await settle(db, case)
    status = await step_status(db, case)
    assert status.get("S01") == "done" and status.get("S02") == "started", status


async def test_the_seeded_start_event_rows_are_the_ones_wfe_0011_migrates_to(
    db: AsyncConnection,  # noqa: F811
) -> None:
    """The rows the seed loads are the end state of the release plus WFE_0011 (db package test)."""
    assert await rows(
        db,
        "SELECT a.position, a.action_type, a.enabled FROM config.event_prerequisite_action a "
        "JOIN config.event_definition d ON d.uid = a.event_definition_uid "
        "WHERE d.event_type = 'salesforce.opportunity.secure_voc' ORDER BY a.position",
    ) == [
        (1, "check_start_event", True),
        (2, "create_tenant", True),
        (3, "create_onboarding", True),
        (13, "record_values", False),
        (14, "add_external_ref", False),
        (15, "create_user", False),
        (16, "record_identifier", False),
        (17, "create_account", False),
    ]


@pytest.mark.parametrize("down", ["case_service_url", "user_service_url"])
async def test_a_service_that_is_down_makes_intake_a_503_with_no_inbox_row_and_the_retry_completes(
    down: str,
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
) -> None:
    """The sender (and the Kafka ingest) retry a 503: nothing may be left that blocks the retry."""
    body = start_event("006-down-" + down[:4])
    before = await stored(db)
    async with build_client(
        db, caller=EVENT_SOURCE, scope=None, **{down: "http://127.0.0.1:9"}
    ) as broken:
        response = await post(broken, body)
    assert response.status_code == 503, response.text
    assert (await stored(db))["inbox"] == before["inbox"]
    retry = await post(client, body)
    assert retry.status_code == 202, retry.text
    assert (await stored(db))["inbox"] == before["inbox"] + 1
