"""Integration tests need a real Kafka: ``KAFKA_TEST_BOOTSTRAP=localhost:9092`` (a throwaway one,
``infra/docker/docker-compose.kafka.yml``). Without it they are skipped. Every test uses its own
topics, so they do not touch each other or a real topic."""

from __future__ import annotations

import os
import uuid
from collections.abc import AsyncIterator

import pytest
from aiokafka import AIOKafkaConsumer
from aiokafka.admin import AIOKafkaAdminClient, NewTopic

from mckesson_kafka import KafkaSettings, RawMessage


@pytest.fixture(scope="session")
def settings() -> KafkaSettings:
    bootstrap = os.environ.get("KAFKA_TEST_BOOTSTRAP", "").strip()
    if not bootstrap:
        pytest.skip("KAFKA_TEST_BOOTSTRAP is not set")
    return KafkaSettings(bootstrap_servers=bootstrap)


@pytest.fixture
async def topics(settings: KafkaSettings) -> AsyncIterator[tuple[str, str]]:
    """A source topic and its dead-letter topic, one partition each."""
    suffix = uuid.uuid4().hex[:10]
    names = (f"test.source.{suffix}", f"test.source.{suffix}.dead-letter")
    admin = AIOKafkaAdminClient(**settings.client_options())
    await admin.start()
    try:
        await admin.create_topics(
            [NewTopic(n, num_partitions=1, replication_factor=1) for n in names]
        )
        yield names
        await admin.delete_topics(list(names))
    finally:
        await admin.close()


async def read_all(settings: KafkaSettings, topic: str, expect: int) -> list[RawMessage]:
    """Everything on a topic, from the start, until ``expect`` messages or 10 seconds."""
    consumer = AIOKafkaConsumer(
        topic, group_id=None, auto_offset_reset="earliest", **settings.client_options()
    )
    await consumer.start()
    out: list[RawMessage] = []
    try:
        for _ in range(10):
            batches = await consumer.getmany(timeout_ms=1000)
            for batch in batches.values():
                out += [
                    RawMessage(
                        r.topic, r.partition, r.offset, r.value or b"", r.key, dict(r.headers or [])
                    )
                    for r in batch
                ]
            if len(out) >= expect:
                break
    finally:
        await consumer.stop()
    return out
