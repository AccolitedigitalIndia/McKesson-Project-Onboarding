"""How a broker failure reaches the caller: always as ``SourceError``, never as aiokafka's error
(so a service does not depend on the client library), and never carrying a message value."""

from __future__ import annotations

from collections.abc import AsyncIterator
from typing import Any

import pytest
from aiokafka.errors import CommitFailedError, KafkaError

from mckesson_kafka import KafkaSettings, KafkaSource, RawMessage, SourceError

MESSAGE = RawMessage("t", 0, 7, b"secret body", b"k")


_made: list[KafkaSource] = []


def source() -> KafkaSource:
    s = KafkaSource(
        KafkaSettings("localhost:9092"), topic="t", group_id="g", dead_letter_topic="t.dead-letter"
    )
    _made.append(s)
    return s


@pytest.fixture(autouse=True)
async def _close_clients() -> AsyncIterator[None]:
    """The sources here never start their real clients: close them so nothing is left open."""
    yield
    while _made:
        s = _made.pop()
        real_consumer = getattr(s, "_real_consumer", None)
        if real_consumer is not None:
            await real_consumer.stop()
        await getattr(s, "_real_publisher", s._publisher).stop()


class FailingConsumer:
    def __init__(self, error: Exception) -> None:
        self.error = error
        self.committed: dict[Any, int] = {}

    async def commit(self, offsets: dict[Any, int]) -> None:
        raise self.error


class FailingPublisher:
    async def publish(self, *args: Any, **kwargs: Any) -> None:
        raise SourceError("publish", "KafkaTimeoutError")


async def test_a_failed_commit_is_a_source_error_with_the_class_name_only() -> None:
    s = source()
    s._real_consumer = s._consumer  # type: ignore[attr-defined]
    s._consumer = FailingConsumer(CommitFailedError("rebalanced: secret body"))  # type: ignore[assignment]
    with pytest.raises(SourceError) as caught:
        await s.commit(MESSAGE)
    assert (caught.value.operation, caught.value.reason) == ("commit", "CommitFailedError")
    assert "secret" not in str(caught.value)


async def test_a_failed_dead_letter_is_a_source_error() -> None:
    s = source()
    s._real_publisher = s._publisher  # type: ignore[attr-defined]
    s._publisher = FailingPublisher()  # type: ignore[assignment]
    with pytest.raises(SourceError) as caught:
        await s.dead_letter(MESSAGE, "invalid_message")
    assert (caught.value.operation, caught.value.reason) == ("dead_letter", "KafkaTimeoutError")


def test_the_dead_letter_topic_cannot_be_the_source_topic() -> None:
    with pytest.raises(ValueError):
        KafkaSource(KafkaSettings("localhost:9092"), topic="t", group_id="g", dead_letter_topic="t")


def test_kafka_errors_are_not_source_errors() -> None:
    assert not issubclass(KafkaError, SourceError)
