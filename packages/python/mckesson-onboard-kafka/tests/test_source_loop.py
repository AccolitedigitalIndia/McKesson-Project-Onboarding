"""The source's polling loop with a scripted consumer: a broker that is briefly away is waited for,
one that stays away ends the process, and a partition handed over during a wait loses nothing.

What a real broker does is in ``itests/``; here the consumer is a stand-in so a failure or a
rebalance can be made to happen at an exact point."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator, Callable
from types import SimpleNamespace
from typing import Any

import pytest
from aiokafka import TopicPartition
from aiokafka.errors import KafkaConnectionError

from mckesson_kafka import KafkaSettings, KafkaSource, SourceError

P1 = TopicPartition("t", 0)
P2 = TopicPartition("t", 1)


class ScriptedConsumer:
    """``getmany`` answers from a script: an exception is raised, a dict is returned."""

    def __init__(self, script: list[Any], assignments: list[set[TopicPartition]] | None = None):
        self.script = list(script)
        self.assignments = list(assignments or [{P1}])
        self.paused: list[tuple[TopicPartition, ...]] = []
        self.resumed: list[tuple[TopicPartition, ...]] = []
        self.sought: list[tuple[TopicPartition, int]] = []
        self.polls = 0

    def assignment(self) -> set[TopicPartition]:
        return self.assignments.pop(0) if len(self.assignments) > 1 else self.assignments[0]

    def pause(self, *partitions: TopicPartition) -> None:
        self.paused.append(partitions)

    def resume(self, *partitions: TopicPartition) -> None:
        self.resumed.append(partitions)

    def seek(self, partition: TopicPartition, offset: int) -> None:
        self.sought.append((partition, offset))

    async def getmany(self, **_: Any) -> dict[TopicPartition, list[Any]]:
        self.polls += 1
        await asyncio.sleep(0.001)
        if not self.script:
            return {}
        step = self.script.pop(0)
        if isinstance(step, Exception):
            raise step
        return dict(step)


@pytest.fixture
async def make_source() -> AsyncIterator[Callable[..., KafkaSource]]:
    made: list[KafkaSource] = []

    def factory(consumer: ScriptedConsumer, **options: Any) -> KafkaSource:
        s = KafkaSource(
            KafkaSettings("localhost:9092"),
            topic="t",
            group_id="g",
            dead_letter_topic="t.dead-letter",
            poll_timeout_ms=10,
            **options,
        )
        made.append(s)
        s._real_consumer = s._consumer  # type: ignore[attr-defined]
        s._consumer = consumer  # type: ignore[assignment]

        async def no_wait(seconds: float) -> None:
            return None

        s._pause_for = no_wait  # type: ignore[method-assign]
        return s

    yield factory
    for s in made:  # the real clients were never started: close them so nothing is left open
        await s._real_consumer.stop()  # type: ignore[attr-defined]
        await s._publisher.stop()


async def first(source: KafkaSource) -> Any:
    async for message in source.messages():
        source.request_stop()
        return message
    return None


async def test_a_broker_that_is_briefly_away_is_waited_for(
    make_source: Callable[..., KafkaSource],
) -> None:
    record = SimpleNamespace(topic="t", partition=0, offset=3, value=b"x", key=None, headers=[])
    consumer = ScriptedConsumer([KafkaConnectionError(), KafkaConnectionError(), {P1: [record]}])
    message = await first(make_source(consumer))
    assert message is not None and message.offset == 3
    assert consumer.polls == 3


async def test_a_broker_that_stays_away_ends_the_loop_with_a_source_error(
    make_source: Callable[..., KafkaSource],
) -> None:
    consumer = ScriptedConsumer([KafkaConnectionError()] * 5)
    with pytest.raises(SourceError) as caught:
        await first(make_source(consumer, max_poll_failures=3))
    assert (caught.value.operation, caught.value.reason) == ("poll", "KafkaConnectionError")
    assert consumer.polls == 3


async def test_a_success_resets_the_count_of_failures(
    make_source: Callable[..., KafkaSource],
) -> None:
    record = SimpleNamespace(topic="t", partition=0, offset=1, value=b"x", key=None, headers=[])
    # two failures, a success, two more failures: under the limit of 3 each time
    consumer = ScriptedConsumer(
        [KafkaConnectionError(), KafkaConnectionError(), {}, KafkaConnectionError(),
         KafkaConnectionError(), {P1: [record]}]
    )  # fmt: skip
    seen = []
    source = make_source(consumer, max_poll_failures=3)
    async for message in source.messages():
        if message is not None:
            seen.append(message)
            source.request_stop()
    assert len(seen) == 1


async def test_a_partition_handed_over_during_a_wait_is_paused_and_its_records_are_not_dropped(
    make_source: Callable[..., KafkaSource],
) -> None:
    """The bug this guards: records fetched for a partition that arrived mid-wait were thrown away
    and the position moved past them, so the next commit skipped messages nobody had processed."""
    record = SimpleNamespace(offset=5)
    consumer = ScriptedConsumer(
        script=[{}, {P2: [record]}, {}],
        assignments=[{P1}, {P1, P2}],  # P2 arrives after the first poll of the wait
    )
    source = make_source(consumer)
    stopped = await source.idle(0.3)
    assert stopped is False
    assert (P2, 5) in consumer.sought  # the position is put back to the first record it returned
    assert any(P2 in call for call in consumer.paused)
    # everything the consumer still owns is resumed at the end
    assert set(consumer.resumed[-1]) == {P1, P2}


async def test_a_poll_failure_during_a_wait_does_not_end_it(
    make_source: Callable[..., KafkaSource],
) -> None:
    consumer = ScriptedConsumer([KafkaConnectionError(), {}])
    source = make_source(consumer)
    assert await source.idle(0.1) is False
    assert consumer.resumed  # the partitions were resumed after the wait


def test_at_least_one_failure_must_be_allowed() -> None:
    with pytest.raises(ValueError):
        KafkaSource(
            KafkaSettings("localhost:9092"),
            topic="t",
            group_id="g",
            dead_letter_topic="t.dead-letter",
            max_poll_failures=0,
        )
