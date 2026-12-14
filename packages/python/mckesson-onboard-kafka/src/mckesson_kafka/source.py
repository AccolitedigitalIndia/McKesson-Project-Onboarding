"""The channel a service reads from: a ``MessageSource``, and ``KafkaSource`` that is one.

A source hands out messages one at a time, commits the ones that are done, and takes the ones that
can never be processed to a dead-letter topic. Nothing past the interface knows it is Kafka, so a
service's processing can be tested with a scripted fake (``tests/``), while the Kafka behaviour is
tested against a real broker (``itests/``).

Rules a ``KafkaSource`` keeps:

- **No auto-commit.** An offset is committed only by ``commit`` (offset + 1), after the service has
  finished with the message. A crash before that delivers the message again: the service must
  tolerate that (a dedupe key).
- **The consumer stays in its group while a message is retried.** ``idle`` pauses the partitions and
  keeps polling, so a long wait is not a ``max_poll_interval_ms`` timeout and a rebalance.
- **A dead letter is acknowledged by all replicas before the source offset is committed**
  (``KafkaPublisher``: ``acks=all``, idempotent). If publishing it fails, ``dead_letter`` raises and
  the caller must not commit.
- **Stopping is a request.** ``request_stop`` ends ``messages`` after the current poll and wakes
  ``idle``; ``stop`` closes the clients, once, after the processing of the last message returned.
"""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Protocol

from aiokafka import AIOKafkaConsumer, TopicPartition
from aiokafka.errors import KafkaError
from mckesson_logging import get_logger

from mckesson_kafka.errors import SourceError
from mckesson_kafka.publisher import KafkaPublisher
from mckesson_kafka.settings import KafkaSettings

log = get_logger(__name__)


@dataclass(frozen=True)
class RawMessage:
    """What came off the channel, before it is read. ``value`` may not even be JSON."""

    topic: str
    partition: int
    offset: int
    value: bytes
    key: bytes | None = None
    headers: dict[str, bytes] = field(default_factory=dict)


class MessageSource(Protocol):
    async def start(self) -> None: ...

    async def stop(self) -> None:
        """Close the clients. Safe to call more than once."""
        ...

    def request_stop(self) -> None:
        """Ask ``messages`` to end after the current poll and ``idle`` to return. Closes nothing."""
        ...

    def messages(self) -> AsyncIterator[RawMessage | None]:
        """The messages in order, until a stop is requested. Yields ``None`` when a poll found
        nothing, so the caller can show it is alive. Does not mark a message done."""
        ...

    async def idle(self, seconds: float) -> bool:
        """Wait while staying in the consumer group. True if a stop was requested."""
        ...

    async def commit(self, message: RawMessage) -> None:
        """This message and the ones before it are done. Raises ``SourceError``."""
        ...

    async def dead_letter(self, message: RawMessage, reason: str) -> None:
        """Keep this message, with the reason, where a person can see it. ``reason`` is a short
        code, never a value from the message. Raises ``SourceError``; the caller then does not
        commit."""
        ...


class KafkaSource:
    def __init__(
        self,
        settings: KafkaSettings,
        *,
        topic: str,
        group_id: str,
        dead_letter_topic: str,
        max_poll_interval_ms: int = 300_000,
        poll_timeout_ms: int = 1000,
        max_poll_failures: int = 5,
    ) -> None:
        if topic == dead_letter_topic:
            raise ValueError("the dead-letter topic must not be the source topic")
        if max_poll_failures < 1:
            raise ValueError("max_poll_failures must be at least 1")
        self._max_poll_failures = max_poll_failures
        self._topic = topic
        self._group_id = group_id
        self._dead_letter_topic = dead_letter_topic
        self._poll_ms = poll_timeout_ms
        self._consumer = AIOKafkaConsumer(
            topic,
            group_id=group_id,
            enable_auto_commit=False,
            auto_offset_reset="earliest",
            max_poll_interval_ms=max_poll_interval_ms,
            **settings.client_options(),
        )
        self._publisher = KafkaPublisher(settings)
        self._stop_requested = False
        self._started = False

    async def start(self) -> None:
        await self._consumer.start()
        try:
            await self._publisher.start()
        except BaseException:
            await self._consumer.stop()
            raise
        self._started = True
        log.info("kafka_source_started", topic=self._topic, group_id=self._group_id)

    async def stop(self) -> None:
        if not self._started:
            return
        self._started = False
        try:
            await self._publisher.stop()
        finally:
            await self._consumer.stop()
        log.info("kafka_source_stopped", topic=self._topic, group_id=self._group_id)

    def request_stop(self) -> None:
        self._stop_requested = True

    async def _pause_for(self, seconds: float) -> None:
        """Sleep, in short slices so a stop request is not kept waiting."""
        loop = asyncio.get_running_loop()
        deadline = loop.time() + seconds
        while not self._stop_requested and (left := deadline - loop.time()) > 0:
            await asyncio.sleep(min(0.5, left))

    async def messages(self) -> AsyncIterator[RawMessage | None]:
        failures = 0
        while not self._stop_requested:
            try:
                batches = await self._consumer.getmany(timeout_ms=self._poll_ms, max_records=1)
            except KafkaError as exc:
                # a broker that is briefly away is normal: wait and ask again, and give up
                # (the process restarts) only when it stays away
                failures += 1
                error_type = type(exc).__name__
                if failures >= self._max_poll_failures:
                    log.error(
                        "kafka_poll_failed",
                        topic=self._topic,
                        error_type=error_type,
                        consecutive_failures=failures,
                        giving_up=True,
                    )
                    raise SourceError("poll", error_type) from None
                log.warning(
                    "kafka_poll_failed",
                    topic=self._topic,
                    error_type=error_type,
                    consecutive_failures=failures,
                    giving_up=False,
                )
                await self._pause_for(min(2.0**failures, 10.0))
                continue
            failures = 0
            records = [record for batch in batches.values() for record in batch]
            if not records:
                yield None
                continue
            for record in records:
                yield RawMessage(
                    topic=record.topic,
                    partition=record.partition,
                    offset=record.offset,
                    value=record.value or b"",
                    key=record.key,
                    headers=dict(record.headers or []),
                )

    async def idle(self, seconds: float) -> bool:
        if self._stop_requested:
            return True
        loop = asyncio.get_running_loop()
        deadline = loop.time() + seconds
        paused: set[TopicPartition] = set()
        try:
            while not self._stop_requested and (left := deadline - loop.time()) > 0:
                # pause what is assigned NOW: a rebalance during the wait may have given this
                # consumer a partition it did not have when the wait began
                assigned = set(self._consumer.assignment())
                self._consumer.pause(*assigned)
                paused |= assigned
                try:
                    # nothing is fetched for paused partitions: this call is the poll that keeps
                    # the consumer in its group, and it returns after at most the timeout
                    batches = await self._consumer.getmany(
                        timeout_ms=max(1, int(min(self._poll_ms, left * 1000)))
                    )
                except KafkaError as exc:
                    log.warning(
                        "kafka_poll_failed",
                        topic=self._topic,
                        error_type=type(exc).__name__,
                        during="idle",
                    )
                    await self._pause_for(min(1.0, max(0.0, deadline - loop.time())))
                    continue
                # a partition that arrived after the pause above can still return records: they
                # are not ours to drop, so put the position back to the first one and pause it
                for partition, batch in batches.items():
                    if batch:
                        self._consumer.seek(partition, batch[0].offset)
                        self._consumer.pause(partition)
                        paused.add(partition)
        finally:
            # a rebalance may have taken some away: resume only what is still ours
            self._consumer.resume(*(paused & set(self._consumer.assignment())))
        return self._stop_requested

    async def commit(self, message: RawMessage) -> None:
        partition = TopicPartition(message.topic, message.partition)
        try:
            # the committed offset is the next one to read
            await self._consumer.commit({partition: message.offset + 1})
        except KafkaError as exc:
            raise SourceError("commit", type(exc).__name__) from None

    async def dead_letter(self, message: RawMessage, reason: str) -> None:
        headers = [
            ("dead_letter_reason", reason.encode()),
            ("dead_lettered_at", datetime.now(UTC).isoformat().encode()),
            ("source_topic", message.topic.encode()),
            ("source_partition", str(message.partition).encode()),
            ("source_offset", str(message.offset).encode()),
        ]
        try:
            await self._publisher.publish(
                self._dead_letter_topic, message.value, key=message.key, headers=headers
            )
        except SourceError as exc:
            raise SourceError("dead_letter", exc.reason) from None
