"""An idempotent producer: ``acks=all``, so a message the broker acknowledged survives a leader
change, and idempotence, so a retry inside the client does not duplicate it."""

from __future__ import annotations

from typing import Any

from aiokafka import AIOKafkaProducer
from aiokafka.errors import KafkaError

from mckesson_kafka.errors import SourceError
from mckesson_kafka.settings import KafkaSettings


class KafkaPublisher:
    def __init__(self, settings: KafkaSettings, **producer_options: Any) -> None:
        # the client is made in ``start``, so a publisher that is never started holds nothing open
        self._options = {**settings.client_options(), **producer_options}
        self._producer: AIOKafkaProducer | None = None

    async def start(self) -> None:
        producer = AIOKafkaProducer(acks="all", enable_idempotence=True, **self._options)
        await producer.start()
        self._producer = producer

    async def stop(self) -> None:
        if self._producer is not None:
            producer, self._producer = self._producer, None
            await producer.stop()

    async def publish(
        self,
        topic: str,
        value: bytes,
        key: bytes | None = None,
        headers: list[tuple[str, bytes]] | None = None,
    ) -> tuple[int, int]:
        """Publish and wait for the broker's acknowledgement. Returns (partition, offset)."""
        if self._producer is None:
            raise RuntimeError("the publisher is not started: call start() first")
        try:
            sent = await self._producer.send_and_wait(topic, value, key=key, headers=headers)
        except KafkaError as exc:
            raise SourceError("publish", type(exc).__name__) from None
        return int(sent.partition), int(sent.offset)
