"""A token bucket that keeps calls to one vendor under its rate limit (ADR-0011 D5).

``rate`` tokens are added per second up to ``burst``; each request takes one and waits if none is
left. Callers are served in the order they asked. The limit is per process: with several runner
replicas the vendor sees the sum, so set ``rate`` to the vendor's limit divided by the replicas.
"""

from __future__ import annotations

import asyncio
import time
from collections.abc import Awaitable, Callable


class RateLimiter:
    def __init__(
        self,
        rate: float,
        burst: int = 1,
        *,
        clock: Callable[[], float] | None = None,
        sleep: Callable[[float], Awaitable[None]] | None = None,
    ) -> None:
        if rate <= 0:
            raise ValueError("the rate must be more than 0")
        if burst < 1:
            raise ValueError("the burst must be at least 1")
        self._rate = rate
        self._burst = float(burst)
        # The last two exist so tests can run the limiter without really waiting.
        self._clock = clock or time.monotonic
        self._sleep = sleep or asyncio.sleep
        self._tokens = self._burst
        self._updated = self._clock()
        self._lock = asyncio.Lock()

    async def acquire(self) -> None:
        """Take one token, waiting for it if the bucket is empty."""
        async with self._lock:
            while True:
                now = self._clock()
                self._tokens = min(self._burst, self._tokens + (now - self._updated) * self._rate)
                self._updated = now
                # a hair of tolerance: after sleeping exactly the missing time, float rounding can
                # leave the bucket at 0.9999999999 and the loop would wait again for nothing
                if self._tokens >= 1.0 - 1e-9:
                    self._tokens -= 1.0
                    return
                await self._sleep((1.0 - self._tokens) / self._rate)
