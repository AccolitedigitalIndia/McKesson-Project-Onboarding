from __future__ import annotations

import pytest
from thirdparty_client.retry import backoff_delay, is_retryable_status
from thirdparty_client.services import RetryPolicy

POLICY = RetryPolicy()
FULL = lambda: 1.0  # noqa: E731 - jitter that changes nothing


@pytest.mark.parametrize("status", [429, 502, 503, 504])
def test_these_statuses_are_retried(status: int) -> None:
    assert is_retryable_status(status) is True


@pytest.mark.parametrize("status", [200, 301, 400, 401, 403, 404, 422, 500])
def test_these_statuses_are_not_retried(status: int) -> None:
    assert is_retryable_status(status) is False


@pytest.mark.parametrize(
    ("attempt", "expected"), [(1, 0.5), (2, 1.0), (3, 2.0), (4, 4.0), (9, 4.0)]
)
def test_the_delay_doubles_and_is_capped(attempt: int, expected: float) -> None:
    assert backoff_delay(POLICY, attempt, None, FULL) == expected


def test_jitter_scales_the_delay_down() -> None:
    assert backoff_delay(POLICY, 2, None, lambda: 0.5) == 0.5


def test_retry_after_seconds_is_honoured_without_jitter() -> None:
    assert backoff_delay(POLICY, 1, "7", lambda: 0.5) == 7.0


def test_retry_after_is_capped() -> None:
    assert backoff_delay(POLICY, 1, "999", FULL) == 10.0


@pytest.mark.parametrize("header", ["soon", "", "-3", "Wed, 21 Oct 2026 07:28:00 GMT"])
def test_an_unusable_retry_after_falls_back_to_the_backoff(header: str) -> None:
    assert backoff_delay(POLICY, 2, header, FULL) == 1.0
