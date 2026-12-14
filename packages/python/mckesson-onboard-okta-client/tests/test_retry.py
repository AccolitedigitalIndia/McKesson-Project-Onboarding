"""The retry rules on their own: which statuses retry and how long to wait. No HTTP, no sleeping."""

from __future__ import annotations

import random
from datetime import UTC, datetime
from email.utils import format_datetime

import httpx
import pytest
from okta_client.retry import RetryPolicy, is_retryable_status, retry_delay

NOW = 1_000_000.0
NO_JITTER = RetryPolicy(jitter=False)


def response(**headers: str) -> httpx.Response:
    return httpx.Response(429, headers=headers)


@pytest.mark.parametrize("status", [429, 500, 502, 503, 504])
def test_rate_limit_and_server_errors_are_retried(status: int) -> None:
    assert is_retryable_status(status)


@pytest.mark.parametrize("status", [200, 201, 400, 401, 403, 404, 409, 501])
def test_everything_else_is_not(status: int) -> None:
    assert not is_retryable_status(status)


def test_retry_after_in_seconds_is_used_as_given() -> None:
    delay = retry_delay(
        response(**{"retry-after": "2"}), 0, NO_JITTER, now=NOW, rng=random.Random()
    )
    assert delay == 2.0


def test_retry_after_as_an_http_date_is_the_time_until_then() -> None:
    when = format_datetime(datetime.fromtimestamp(NOW + 5, UTC), usegmt=True)
    delay = retry_delay(
        response(**{"retry-after": when}), 0, NO_JITTER, now=NOW, rng=random.Random()
    )
    assert delay == 5.0


def test_rate_limit_reset_is_the_time_until_the_window_resets() -> None:
    headers = {"x-rate-limit-reset": str(int(NOW) + 7)}
    assert retry_delay(response(**headers), 0, NO_JITTER, now=NOW, rng=random.Random()) == 7.0


def test_a_reset_time_in_the_past_means_no_wait() -> None:
    headers = {"x-rate-limit-reset": str(int(NOW) - 30)}
    assert retry_delay(response(**headers), 0, NO_JITTER, now=NOW, rng=random.Random()) == 0.0


def test_retry_after_wins_over_the_reset_time() -> None:
    headers = {"retry-after": "1", "x-rate-limit-reset": str(int(NOW) + 50)}
    assert retry_delay(response(**headers), 0, NO_JITTER, now=NOW, rng=random.Random()) == 1.0


def test_oktas_own_hint_is_not_cut_to_the_exponential_ceiling() -> None:
    # max_delay (5 s) limits our own back-off, not what Okta asks for; the total budget decides.
    delay = retry_delay(
        response(**{"retry-after": "9"}), 0, NO_JITTER, now=NOW, rng=random.Random()
    )
    assert delay == 9.0


def test_an_unreadable_hint_falls_back_to_the_back_off() -> None:
    delay = retry_delay(
        response(**{"retry-after": "soon"}), 0, NO_JITTER, now=NOW, rng=random.Random()
    )
    assert delay == 0.5


def test_without_a_hint_the_wait_doubles_up_to_the_ceiling() -> None:
    delays = [retry_delay(None, n, NO_JITTER, now=NOW, rng=random.Random()) for n in range(6)]
    assert delays == [0.5, 1.0, 2.0, 4.0, 5.0, 5.0]


def test_jitter_keeps_the_wait_in_the_upper_half_of_the_step() -> None:
    policy = RetryPolicy(jitter=True)
    rng = random.Random(7)
    for attempt, ceiling in [(0, 0.5), (1, 1.0), (2, 2.0), (4, 5.0)]:
        waits = [retry_delay(None, attempt, policy, now=NOW, rng=rng) for _ in range(200)]
        assert min(waits) >= ceiling / 2
        assert max(waits) <= ceiling
        assert len(set(waits)) > 1  # it really varies


def test_a_policy_cannot_be_negative() -> None:
    with pytest.raises(ValueError):
        RetryPolicy(max_retries=-1)
    with pytest.raises(ValueError):
        RetryPolicy(max_total_wait=-1.0)
