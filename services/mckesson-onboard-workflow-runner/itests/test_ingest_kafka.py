"""The ingest against a real Kafka: the real source and loop, with a fake runner on the HTTP side.

Needs ``KAFKA_TEST_BOOTSTRAP=localhost:9092`` (a throwaway broker: ``docker compose -f
infra/docker/docker-compose.kafka.yml up -d``); skipped without it. Each test makes its own topics.
"""

from __future__ import annotations

import asyncio
import json
import os
import uuid
from collections.abc import AsyncIterator, Callable

import httpx
import pytest
from aiokafka import AIOKafkaConsumer
from aiokafka.admin import AIOKafkaAdminClient, NewTopic
from mckesson_kafka import KafkaPublisher, KafkaSettings, KafkaSource

from app.ingest.forwarder import Forwarder
from app.ingest.health import Health
from app.ingest.processor import RetryPolicy, run
from testing.ingest_fakes import FakeAuth
from testing.ingest_helpers import DEDUPE_KEY, start_message
from testing.ingest_runner import Runner, error

pytestmark = pytest.mark.integration
FAST = RetryPolicy(base_seconds=0.01, cap_seconds=0.05, max_conflict_attempts=3)


@pytest.fixture(scope="module")
def kafka() -> KafkaSettings:
    bootstrap = os.environ.get("KAFKA_TEST_BOOTSTRAP", "").strip()
    if not bootstrap:
        pytest.skip("KAFKA_TEST_BOOTSTRAP is not set")
    return KafkaSettings(bootstrap_servers=bootstrap)


@pytest.fixture
async def topics(kafka: KafkaSettings) -> AsyncIterator[tuple[str, str]]:
    suffix = uuid.uuid4().hex[:10]
    names = (f"test.ingest.{suffix}", f"test.ingest.{suffix}.dead-letter")
    admin = AIOKafkaAdminClient(**kafka.client_options())
    await admin.start()
    try:
        await admin.create_topics([NewTopic(n, 1, 1) for n in names])
        yield names
        await admin.delete_topics(list(names))
    finally:
        await admin.close()


async def publish(kafka: KafkaSettings, topic: str, *bodies: dict | bytes) -> None:
    publisher = KafkaPublisher(kafka)
    await publisher.start()
    try:
        for body in bodies:
            value = body if isinstance(body, bytes) else json.dumps(body).encode()
            await publisher.publish(topic, value, key=b"k")
    finally:
        await publisher.stop()


async def ingest_until(
    kafka: KafkaSettings,
    topics: tuple[str, str],
    group: str,
    runner: Runner,
    done: Callable[[], bool],
) -> None:
    """Run the real loop until ``done()``, then stop it the way a SIGTERM does."""
    source = KafkaSource(
        kafka, topic=topics[0], group_id=group, dead_letter_topic=topics[1], poll_timeout_ms=200
    )
    client = httpx.AsyncClient(transport=httpx.MockTransport(runner), base_url="http://runner")
    task = asyncio.create_task(run(source, Forwarder(client, FakeAuth()), FAST, Health(60)))
    try:
        for _ in range(150):
            if done() or task.done():
                break
            await asyncio.sleep(0.1)
        await asyncio.sleep(0.5)  # let the commit after the last answer happen
    finally:
        source.request_stop()
        await asyncio.wait_for(task, 15)


async def dead_letters(kafka: KafkaSettings, topic: str, expect: int) -> list:
    consumer = AIOKafkaConsumer(
        topic, group_id=None, auto_offset_reset="earliest", **kafka.client_options()
    )
    await consumer.start()
    out: list = []
    try:
        for _ in range(10):
            for batch in (await consumer.getmany(timeout_ms=1000)).values():
                out += batch
            if len(out) >= expect:
                break
    finally:
        await consumer.stop()
    return out


async def test_a_start_message_reaches_the_runner_and_is_not_delivered_again(
    kafka: KafkaSettings, topics: tuple[str, str]
) -> None:
    await publish(kafka, topics[0], start_message())
    group, runner = f"g-{uuid.uuid4().hex[:8]}", Runner()
    await ingest_until(kafka, topics, group, runner, lambda: len(runner.requests) >= 1)
    body = json.loads(runner.requests[0].content)
    assert body["event_type"] == "salesforce.opportunity.secure_voc"
    assert body["dedupe_key"] == DEDUPE_KEY
    assert body["subject"] == {"opportunity_id": "006-4411"}

    again = Runner()  # a restart in the same group: the offset was committed
    await ingest_until(kafka, topics, group, again, lambda: len(again.requests) >= 1)
    assert again.requests == []


async def test_messages_that_cannot_work_are_set_aside_and_the_ones_after_them_still_go(
    kafka: KafkaSettings, topics: tuple[str, str]
) -> None:
    bad = b'{"hello": "world"}'
    unsupported = json.dumps(
        {"id": "x", "type": "salesforce.opportunity.edited", "schema_version": 1, "data": {}}
    ).encode()
    await publish(kafka, topics[0], bad, unsupported, start_message("after"))
    runner = Runner()
    await ingest_until(
        kafka, topics, f"g-{uuid.uuid4().hex[:8]}", runner, lambda: len(runner.requests) >= 1
    )
    assert json.loads(runner.requests[0].content)["dedupe_key"] == DEDUPE_KEY

    kept = await dead_letters(kafka, topics[1], 2)
    assert [dict(r.headers)["dead_letter_reason"] for r in kept] == [
        b"invalid_message",
        b"unsupported_type",
    ]
    assert [r.value for r in kept] == [bad, unsupported], "the body is kept as it came"


async def test_a_runner_that_is_down_for_a_while_is_waited_for(
    kafka: KafkaSettings, topics: tuple[str, str]
) -> None:
    await publish(kafka, topics[0], start_message())
    runner = Runner(httpx.ConnectError("down"), error(503), error(401, "unauthorized"))
    await ingest_until(
        kafka, topics, f"g-{uuid.uuid4().hex[:8]}", runner, lambda: len(runner.requests) >= 4
    )
    assert len(runner.requests) == 4 and runner.requests[-1] is not None
    assert await dead_letters(kafka, topics[1], 1) == [], "nothing was set aside for it"


async def test_an_ignored_start_is_committed_not_dead_lettered(
    kafka: KafkaSettings, topics: tuple[str, str]
) -> None:
    """The runner answers 202 ``ignored`` for an existing customer: the message is done."""
    await publish(kafka, topics[0], start_message("ignored-1"))
    ignored = httpx.Response(202, json={"status": "ignored", "reason": "existing_customer"})
    group, runner = f"g-{uuid.uuid4().hex[:8]}", Runner(ignored)
    await ingest_until(kafka, topics, group, runner, lambda: len(runner.requests) >= 1)
    again = Runner()
    await ingest_until(kafka, topics, group, again, lambda: len(again.requests) >= 1)
    assert again.requests == [], "committed: not delivered again"
    assert await dead_letters(kafka, topics[1], 1) == []
