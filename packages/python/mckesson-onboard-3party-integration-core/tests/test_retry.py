"""The retry rules on their own: which statuses retry and how long to wait. No HTTP, no sleeping."""

from __future__ import annotations

import random
from datetime import UTC, datetime
from email.utils import format_datetime

import httpx
import pytest

from integration_core.retry import (
    RetryPolicy,
    is_retryable_status,
    retry_after_seconds,
    retry_delay,
    worst_case_seconds,
)

NOW = 1_000_000.0
NO_JITTER = RetryPolicy(jitter=False)


def response(status: int = 429, **headers: str) -> httpx.Response:
    return httpx.Response(status, headers=headers)


@pytest.mark.parametrize("status", [429, 500, 502, 503, 504])
def test_rate_limit_and_server_errors_are_retried(status: int) -> None:
    assert is_retryable_status(status)


@pytest.mark.parametrize("status", [200, 201, 400, 401, 403, 404, 409, 501])
def test_everything_else_is_not(status: int) -> None:
    assert not is_retryable_status(status)


def test_retry_after_in_seconds_is_used_as_given() -> None:
    hint = response(**{"retry-after": "2"})
    assert retry_delay(hint, 0, NO_JITTER, now=NOW, rng=random.Random()) == 2.0


def test_retry_after_as_an_http_date_is_the_time_until_then() -> None:
    when = format_datetime(datetime.fromtimestamp(NOW + 5, UTC), usegmt=True)
    assert retry_after_seconds(response(**{"retry-after": when}), now=NOW) == 5.0


def test_a_hint_on_a_503_is_used_too() -> None:
    hint = response(503, **{"retry-after": "3"})
    assert retry_delay(hint, 0, NO_JITTER, now=NOW, rng=random.Random()) == 3.0


def test_a_hint_on_another_status_is_ignored() -> None:
    hint = response(500, **{"retry-after": "30"})
    assert retry_delay(hint, 0, NO_JITTER, now=NOW, rng=random.Random()) == 0.5


def test_an_unreadable_hint_is_ignored() -> None:
    assert retry_after_seconds(response(**{"retry-after": "soon"}), now=NOW) is None
    assert retry_after_seconds(None, now=NOW) is None


def test_without_a_hint_the_wait_doubles_up_to_the_ceiling() -> None:
    rng = random.Random()
    waits = [retry_delay(None, n, NO_JITTER, now=NOW, rng=rng) for n in range(5)]
    assert waits == [0.5, 1.0, 2.0, 4.0, 4.0]


def test_jitter_stays_in_the_upper_half_of_the_range() -> None:
    rng = random.Random(7)
    for _ in range(50):
        wait = retry_delay(None, 1, RetryPolicy(), now=NOW, rng=rng)
        assert 0.5 <= wait <= 1.0


def test_the_worst_case_is_every_attempt_to_its_ceiling_plus_all_the_waiting() -> None:
    assert worst_case_seconds(8.0, RetryPolicy(max_retries=2, max_total_wait=5.0)) == 29.0
    assert worst_case_seconds(8.0, RetryPolicy(max_retries=0, max_total_wait=5.0)) == 13.0


def test_a_bad_policy_is_refused() -> None:
    with pytest.raises(ValueError):
        RetryPolicy(max_retries=-1)
    with pytest.raises(ValueError):
        RetryPolicy(base_delay=-0.1)
