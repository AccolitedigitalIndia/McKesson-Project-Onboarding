"""A scripted message source for the processor tests.

It is a test double, not a way to run the ingest: it exists because a broker cannot be made to
fail a commit or a dead-letter write on demand, and the processor's handling of those is what is
tested. What Kafka itself does (commit offsets, dead-letter headers, staying in the group) is
tested against a real broker: ``packages/python/mckesson-onboard-kafka/itests`` and
``itests/test_ingest_kafka.py``.
"""

from __future__ import annotations

from collections.abc import AsyncIterator

from mckesson_kafka import RawMessage, SourceError


class FakeSource:
    def __init__(
        self,
        messages: list[RawMessage] | None = None,
        *,
        commit_errors: int = 0,
        dead_letter_errors: int = 0,
        stop_on_idle: int | None = None,
    ) -> None:
        self.queue = list(messages or [])
        self.committed: list[RawMessage] = []
        self.dead_lettered: list[tuple[RawMessage, str]] = []
        self.idles: list[float] = []
        self.starts = 0
        self.stops = 0
        self.stop_requested = False
        self._commit_errors = commit_errors
        self._dead_letter_errors = dead_letter_errors
        self._stop_on_idle = stop_on_idle  # request a stop at this idle (1-based)

    async def start(self) -> None:
        self.starts += 1

    async def stop(self) -> None:
        self.stops += 1

    def request_stop(self) -> None:
        self.stop_requested = True

    async def messages(self) -> AsyncIterator[RawMessage | None]:
        while self.queue and not self.stop_requested:
            yield self.queue.pop(0)

    async def idle(self, seconds: float) -> bool:
        self.idles.append(seconds)
        if self._stop_on_idle is not None and len(self.idles) >= self._stop_on_idle:
            self.stop_requested = True
        return self.stop_requested

    async def commit(self, message: RawMessage) -> None:
        if self._commit_errors:
            self._commit_errors -= 1
            raise SourceError("commit", "CommitFailedError")
        self.committed.append(message)

    async def dead_letter(self, message: RawMessage, reason: str) -> None:
        if self._dead_letter_errors:
            self._dead_letter_errors -= 1
            raise SourceError("dead_letter", "KafkaTimeoutError")
        self.dead_lettered.append((message, reason))


class FakeAuth:
    """A ``RequestAuth`` that hands out numbered bearer tokens: a new one after ``invalidate``."""

    def __init__(self, error: Exception | None = None) -> None:
        self.issued = 1
        self.invalidated = 0
        self.error = error

    async def headers(self) -> dict[str, str]:
        if self.error is not None:
            raise self.error
        return {"Authorization": f"Bearer token-{self.issued}"}

    async def invalidate(self) -> None:
        self.invalidated += 1
        self.issued += 1
