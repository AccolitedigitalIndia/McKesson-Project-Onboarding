"""The whole chain, nothing faked on the way: a MuleSoft message on a real Kafka topic, the real
ingest loop, the runner's ``POST /events``, and the real user-service and case-service behind it.

Needs ``KAFKA_TEST_BOOTSTRAP=localhost:9092`` (see ``test_ingest_kafka``); skipped without it.
"""

from __future__ import annotations

import asyncio
import uuid
from typing import Any

import pytest
from mckesson_kafka import KafkaSettings, KafkaSource
from sqlalchemy.ext.asyncio import AsyncConnection

from app.callers import EVENT_SOURCE
from app.ingest.forwarder import Forwarder
from app.ingest.health import Health
from app.ingest.processor import run
from itests.helpers import EVENT_TOKEN, build_client, db, settle, step_status  # noqa: F401
from itests.test_evaluation import rows
from itests.test_ingest_kafka import FAST, kafka, publish, topics  # noqa: F401  (fixtures)
from testing.ingest_helpers import start_message

pytestmark = pytest.mark.integration

CONTACT = {"email": "dr.patel@example.com", "first_name": "Amit", "last_name": "Patel"}


async def run_ingest_until(
    settings: KafkaSettings, names: tuple[str, str], forwarder: Forwarder, done: Any
) -> None:
    source = KafkaSource(
        settings,
        topic=names[0],
        group_id=f"g-{uuid.uuid4().hex[:8]}",
        dead_letter_topic=names[1],
        poll_timeout_ms=200,
    )
    task = asyncio.create_task(run(source, forwarder, FAST, Health(60)))
    try:
        for _ in range(300):
            if await done() or task.done():
                break
            await asyncio.sleep(0.2)
    finally:
        source.request_stop()
        await asyncio.wait_for(task, 20)


async def test_a_secure_voc_message_makes_the_tenant_case_user_and_records_end_to_end(
    kafka: KafkaSettings,  # noqa: F811
    topics: tuple[str, str],  # noqa: F811
    db: AsyncConnection,  # noqa: F811
) -> None:
    opportunity = f"006-chain-{uuid.uuid4().hex[:6]}"
    message = start_message(opportunity_id=opportunity, account_id="001-" + opportunity[-6:])
    message["data"]["contact"] = CONTACT
    await publish(kafka, topics[0], message)

    async with build_client(db, caller=EVENT_SOURCE, scope=None) as runner:
        forwarder = Forwarder(runner, EVENT_TOKEN)

        async def case_exists() -> bool:
            found = await rows(
                db,
                "SELECT count(*) FROM runtime.onboarding_case "
                f"WHERE opportunity_id = '{opportunity}'",
            )
            return found == [(1,)]

        await run_ingest_until(kafka, topics, forwarder, case_exists)

    (case, tenant, primary), *_ = await rows(
        db,
        "SELECT uid::text, tenant_uid::text, primary_user_uid::text "
        f"FROM runtime.onboarding_case WHERE opportunity_id = '{opportunity}'",
    )
    assert primary is None, "the contact is made by S01, after intake"
    await settle(db, case)
    # S01: the contact is the tenant's one primary user, linked on the case
    user = await rows(
        db,
        "SELECT u.email, u.status, a.is_primary, c.primary_user_uid = u.uid "
        'FROM runtime.onboarding_case c JOIN onboard."user" u ON u.uid = c.primary_user_uid '
        "JOIN onboard.user_addon_info a ON a.user_uid = u.uid "
        f"WHERE c.uid = '{case}'",
    )
    assert user == [("dr.patel@example.com", "pending_approval", True, True)]
    # the records: the values and the opportunity id as an outside ref
    assert await rows(
        db,
        "SELECT count(*) > 3 FROM runtime.onboarding_case_value "
        f"WHERE onboarding_case_uid = '{case}' AND source_system = 'salesforce'",
    ) == [(True,)]
    assert await rows(
        db,
        "SELECT system, external_id FROM runtime.external_ref "
        f"WHERE onboarding_case_uid = '{case}'",
    ) == [("salesforce", opportunity)]
    # S01's operations all went through (none failed or dead-lettered), and the lookups started.
    # S01 itself ends on Sales' review, which waits for the NPI lookup: the Kafka message has no
    # NPI yet (a gap in the message contract, not in this chain).
    states = {
        r[0]
        for r in await rows(
            db,
            f"SELECT status FROM runtime.outbox_action WHERE onboarding_case_uid = '{case}'",
        )
    }
    assert states == {"done"}, states
    assert (await step_status(db, case)).get("S01") == "started"
