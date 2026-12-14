"""KafkaSource and the publisher against a real broker."""

from __future__ import annotations

import asyncio
import uuid

import pytest

from itests.conftest import read_all
from mckesson_kafka import KafkaPublisher, KafkaSettings, KafkaSource

pytestmark = pytest.mark.integration


def make_source(
    settings: KafkaSettings, topics: tuple[str, str], group: str, **kw: int
) -> KafkaSource:
    return KafkaSource(
        settings,
        topic=topics[0],
        group_id=group,
        dead_letter_topic=topics[1],
        poll_timeout_ms=300,
        **kw,
    )


async def publish(settings: KafkaSettings, topic: str, *values: bytes) -> None:
    publisher = KafkaPublisher(settings)
    await publisher.start()
    try:
        for value in values:
            await publisher.publish(topic, value, key=b"k")
    finally:
        await publisher.stop()


async def take(source: KafkaSource, count: int) -> list:
    out = []
    async for message in source.messages():
        if message is None:
            continue
        out.append(message)
        if len(out) == count:
            break
    return out


async def test_the_publisher_returns_where_a_message_landed(
    settings: KafkaSettings, topics: tuple[str, str]
) -> None:
    publisher = KafkaPublisher(settings)
    await publisher.start()
    try:
        assert await publisher.publish(topics[0], b"a") == (0, 0)
        assert await publisher.publish(topics[0], b"b") == (0, 1)
    finally:
        await publisher.stop()


async def test_the_committed_offset_is_the_next_one_to_read(
    settings: KafkaSettings, topics: tuple[str, str]
) -> None:
    await publish(settings, topics[0], b"m0", b"m1", b"m2")
    group = f"g-{uuid.uuid4().hex[:8]}"
    first = make_source(settings, topics, group)
    await first.start()
    got = await take(first, 2)
    assert [m.offset for m in got] == [0, 1]
    await first.commit(got[0])  # only offset 0 is done
    await first.stop()

    second = make_source(settings, topics, group)
    await second.start()
    try:
        again = await take(second, 1)
    finally:
        await second.stop()
    assert again[0].offset == 1 and again[0].value == b"m1", "the uncommitted one comes again"


async def test_a_dead_letter_keeps_the_body_and_says_why_and_from_where(
    settings: KafkaSettings, topics: tuple[str, str]
) -> None:
    await publish(settings, topics[0], b'{"hello": "world"}')
    source = make_source(settings, topics, f"g-{uuid.uuid4().hex[:8]}")
    await source.start()
    try:
        (message,) = await take(source, 1)
        await source.dead_letter(message, "invalid_message")
    finally:
        await source.stop()
    (kept,) = await read_all(settings, topics[1], 1)
    assert kept.value == b'{"hello": "world"}' and kept.key == b"k"
    assert kept.headers["dead_letter_reason"] == b"invalid_message"
    assert (kept.headers["source_topic"], kept.headers["source_offset"]) == (
        topics[0].encode(),
        b"0",
    )
    assert "dead_lettered_at" in kept.headers


async def test_idle_waits_and_then_the_next_message_still_arrives(
    settings: KafkaSettings, topics: tuple[str, str]
) -> None:
    await publish(settings, topics[0], b"m0", b"m1")
    source = make_source(settings, topics, f"g-{uuid.uuid4().hex[:8]}")
    await source.start()
    try:
        (first,) = await take(source, 1)
        began = asyncio.get_running_loop().time()
        assert await source.idle(1.0) is False
        assert asyncio.get_running_loop().time() - began >= 0.9
        (second,) = await take(source, 1)  # the partition was resumed
    finally:
        await source.stop()
    assert (first.offset, second.offset) == (0, 1)


async def test_idle_returns_at_once_when_a_stop_is_requested(
    settings: KafkaSettings, topics: tuple[str, str]
) -> None:
    source = make_source(settings, topics, f"g-{uuid.uuid4().hex[:8]}")
    await source.start()
    try:
        asyncio.get_running_loop().call_later(0.5, source.request_stop)
        began = asyncio.get_running_loop().time()
        assert await source.idle(30.0) is True
        assert asyncio.get_running_loop().time() - began < 3
    finally:
        await source.stop()


async def test_a_long_wait_does_not_drop_the_consumer_from_its_group(
    settings: KafkaSettings, topics: tuple[str, str]
) -> None:
    """The reason ``idle`` polls: a wait longer than ``max_poll_interval_ms`` must not lose the
    partition, or the commit that follows fails and the process would crash."""
    await publish(settings, topics[0], b"m0")
    source = make_source(settings, topics, f"g-{uuid.uuid4().hex[:8]}", max_poll_interval_ms=6000)
    await source.start()
    try:
        (message,) = await take(source, 1)
        assert await source.idle(9.0) is False  # longer than max_poll_interval_ms
        await source.commit(message)  # raises SourceError if the group was left
    finally:
        await source.stop()


async def test_messages_ends_when_a_stop_is_requested_and_yields_none_when_empty(
    settings: KafkaSettings, topics: tuple[str, str]
) -> None:
    source = make_source(settings, topics, f"g-{uuid.uuid4().hex[:8]}")
    await source.start()
    try:
        seen = []
        async for message in source.messages():
            seen.append(message)
            if len(seen) == 2:
                source.request_stop()
    finally:
        await source.stop()
    assert seen == [None, None]


async def test_stop_can_be_called_twice(settings: KafkaSettings, topics: tuple[str, str]) -> None:
    source = make_source(settings, topics, f"g-{uuid.uuid4().hex[:8]}")
    await source.start()
    await source.stop()
    await source.stop()


async def test_the_dead_letter_topic_cannot_be_the_source_topic(settings: KafkaSettings) -> None:
    with pytest.raises(ValueError):
        KafkaSource(settings, topic="t", group_id="g", dead_letter_topic="t")


async def test_a_partition_handed_over_during_a_wait_loses_no_message(
    settings: KafkaSettings,
) -> None:
    """Two consumers share two partitions. While one is waiting (``idle``, as when it retries a
    message), the other leaves and its partition is handed over, with messages on it. Those
    messages must be delivered afterwards, not fetched and dropped by the wait, which would let a
    later commit skip them."""
    from aiokafka import AIOKafkaProducer
    from aiokafka.admin import AIOKafkaAdminClient, NewTopic

    suffix = uuid.uuid4().hex[:10]
    topic, dead = f"test.rebalance.{suffix}", f"test.rebalance.{suffix}.dead-letter"
    group = f"g-{suffix}"
    admin = AIOKafkaAdminClient(**settings.client_options())
    await admin.start()
    await admin.create_topics([NewTopic(topic, 2, 1), NewTopic(dead, 1, 1)])
    keeper = make_source(settings, (topic, dead), group)  # the one that waits
    leaver = make_source(settings, (topic, dead), group)  # the one that leaves
    producer = AIOKafkaProducer(**settings.client_options(), acks="all")
    try:
        await leaver.start()
        await keeper.start()
        leaver_idle = asyncio.create_task(leaver.idle(60))  # polls, so the group settles
        for _ in range(60):  # until each holds one of the two partitions
            if len(keeper._consumer.assignment()) == 1 and len(leaver._consumer.assignment()) == 1:
                break
            await asyncio.sleep(0.5)
        else:
            pytest.fail("the two consumers never shared the partitions")
        (handed_over,) = leaver._consumer.assignment()
        await producer.start()
        for body in (b"first", b"second"):
            await producer.send_and_wait(topic, body, partition=handed_over.partition)

        keeper_idle = asyncio.create_task(keeper.idle(15))
        await asyncio.sleep(1.5)  # the wait is under way
        leaver.request_stop()
        await leaver_idle
        await leaver.stop()  # leaves the group: its partition goes to the keeper, mid-wait
        await keeper_idle

        got = await asyncio.wait_for(take(keeper, 2), timeout=30)
        assert [m.value for m in got] == [b"first", b"second"]
        assert [m.offset for m in got] == [0, 1]
    finally:
        await producer.stop()
        await keeper.stop()
        await leaver.stop()
        await admin.delete_topics([topic, dead])
        await admin.close()
