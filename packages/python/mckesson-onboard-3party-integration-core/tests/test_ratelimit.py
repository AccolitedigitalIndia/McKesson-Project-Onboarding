"""The token bucket, with a fake clock so nothing really waits."""

from __future__ import annotations

import httpx
import pytest

from integration_core import HttpTransport, RateLimiter


class Clock:
    def __init__(self) -> None:
        self.now = 100.0
        self.sleeps: list[float] = []

    def time(self) -> float:
        return self.now

    async def sleep(self, seconds: float) -> None:
        self.sleeps.append(seconds)
        self.now += seconds


def limiter(rate: float, burst: int, clock: Clock) -> RateLimiter:
    return RateLimiter(rate, burst, clock=clock.time, sleep=clock.sleep)


async def test_a_burst_goes_through_without_waiting() -> None:
    clock = Clock()
    bucket = limiter(5, 3, clock)
    for _ in range(3):
        await bucket.acquire()
    assert clock.sleeps == []


async def test_the_next_call_waits_for_a_token() -> None:
    clock = Clock()
    bucket = limiter(5, 2, clock)
    for _ in range(3):
        await bucket.acquire()
    assert clock.sleeps == [pytest.approx(0.2)]  # one token at 5 per second


async def test_tokens_come_back_with_time_up_to_the_burst() -> None:
    clock = Clock()
    bucket = limiter(5, 2, clock)
    await bucket.acquire()
    await bucket.acquire()
    clock.now += 60  # long idle: the bucket fills to the burst, no further
    await bucket.acquire()
    await bucket.acquire()
    assert clock.sleeps == []
    await bucket.acquire()
    assert clock.sleeps == [pytest.approx(0.2)]


def test_a_bad_limit_is_refused() -> None:
    with pytest.raises(ValueError):
        RateLimiter(0)
    with pytest.raises(ValueError):
        RateLimiter(1, burst=0)


async def test_the_transport_takes_a_token_for_every_attempt() -> None:
    clock = Clock()
    answers = [httpx.Response(503), httpx.Response(200)]

    async def respond(request: httpx.Request) -> httpx.Response:
        return answers.pop(0)

    async def no_wait(seconds: float) -> None:
        return None

    transport = HttpTransport(
        httpx.AsyncClient(transport=httpx.MockTransport(respond)),
        adapter="npi",
        limiter=limiter(1, 1, clock),
        sleep=no_wait,
    )
    response = await transport.request(
        "GET", "https://vendor.example/", operation="npi.lookup", idempotent=True
    )
    assert response.status_code == 200
    assert clock.sleeps == [pytest.approx(1.0)]  # the retry had to wait for its token
