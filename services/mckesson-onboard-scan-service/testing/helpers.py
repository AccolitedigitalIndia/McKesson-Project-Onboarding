"""Shared test types and a scripted ClamAV stand-in."""

from __future__ import annotations

from collections.abc import AsyncIterator, Callable

from app.clamd import ScanVerdict
from app.config import Settings

SettingsFactory = Callable[..., Settings]

TEST_KEY = "k3y-" + "x" * 24


class FakeClamd:
    """Stands in for `ClamdClient`: reads the whole stream, then answers as scripted."""

    def __init__(
        self,
        verdict: ScanVerdict | None = None,
        error: Exception | None = None,
        alive: bool = True,
    ) -> None:
        self.verdict = verdict or ScanVerdict(infected=False)
        self.error = error
        self.alive = alive
        self.received = b""

    async def ping(self) -> bool:
        return self.alive

    async def scan(self, chunks: AsyncIterator[bytes], max_bytes: int) -> tuple[ScanVerdict, int]:
        from app.clamd import ScanTooLarge

        total = 0
        async for chunk in chunks:
            total += len(chunk)
            if total > max_bytes:
                raise ScanTooLarge
            self.received += chunk
        if self.error is not None:
            raise self.error
        return self.verdict, total
