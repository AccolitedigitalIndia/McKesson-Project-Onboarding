"""When to try a call again, and how long to wait. Only idempotent (GET) calls use this."""

from __future__ import annotations

import random
from collections.abc import Callable

from thirdparty_client.services import RetryPolicy

RETRYABLE_STATUSES = frozenset({429, 502, 503, 504})


def is_retryable_status(status: int) -> bool:
    return status in RETRYABLE_STATUSES


def default_jitter() -> float:
    return random.uniform(0.5, 1.0)  # noqa: S311 - spreading retries, not security


def backoff_delay(
    policy: RetryPolicy,
    attempt: int,
    retry_after: str | None,
    jitter: Callable[[], float] = default_jitter,
) -> float:
    """Seconds to wait after attempt number `attempt` (1 is the first) failed.

    A `Retry-After` of whole seconds is honoured up to `retry_after_cap_s`; anything else (a date,
    text, a negative number) falls back to exponential backoff capped at `max_delay_s`, scaled by
    `jitter()` so many callers do not retry in step.
    """
    if retry_after is not None and retry_after.strip().isdigit():
        return min(float(retry_after.strip()), policy.retry_after_cap_s)
    delay = min(policy.base_delay_s * (1 << min(attempt - 1, 30)), policy.max_delay_s)
    return delay * jitter()
