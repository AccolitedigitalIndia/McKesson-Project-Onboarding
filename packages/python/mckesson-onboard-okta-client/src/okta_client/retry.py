"""When to retry an Okta call and how long to wait. Pure functions: no HTTP, no sleeping.

Okta rate-limits per endpoint and answers HTTP 429. The wait is taken from what Okta says
(``Retry-After``, else ``X-Rate-Limit-Reset``) and otherwise grows exponentially. The total time
spent waiting is capped (``RetryPolicy.max_total_wait``): a person is usually waiting on the
request that triggered the call, so a wait that would overshoot the cap is not started.
"""

from __future__ import annotations

import random
from dataclasses import dataclass
from datetime import UTC
from email.utils import parsedate_to_datetime

import httpx

# 429 is Okta's rate limit. The 5xx codes are Okta (or something in front of it) failing for a
# moment. 501 and the other 4xx codes (bad request, bad token, not found, ...) do not get better
# by waiting.
RETRYABLE_STATUSES = frozenset({429, 500, 502, 503, 504})


@dataclass(frozen=True)
class RetryPolicy:
    """How hard to try. The defaults suit a request someone is waiting on."""

    max_retries: int = 3  # retries after the first attempt, so up to 4 requests
    base_delay: float = 0.5  # seconds before the first retry when Okta gave no hint
    max_delay: float = 5.0  # ceiling of one exponential wait (not applied to Okta's own hint)
    max_total_wait: float = 10.0  # all waiting together; request time is not counted
    jitter: bool = True  # spread the exponential wait so callers do not retry in step

    def __post_init__(self) -> None:
        if self.max_retries < 0:
            raise ValueError("max_retries cannot be negative")
        if min(self.base_delay, self.max_delay, self.max_total_wait) < 0:
            raise ValueError("delays cannot be negative")


def is_retryable_status(status_code: int) -> bool:
    return status_code in RETRYABLE_STATUSES


def _from_retry_after(value: str, now: float) -> float | None:
    """``Retry-After`` is either a number of seconds or an HTTP date."""
    try:
        return max(0.0, float(value))
    except ValueError:
        pass
    try:
        moment = parsedate_to_datetime(value)
    except (TypeError, ValueError):
        return None
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=UTC)
    return max(0.0, moment.timestamp() - now)


def _from_rate_limit_reset(value: str, now: float) -> float | None:
    """``X-Rate-Limit-Reset`` is the epoch second at which the limit window resets."""
    try:
        return max(0.0, float(value) - now)
    except ValueError:
        return None


def retry_delay(
    response: httpx.Response | None,
    attempt: int,
    policy: RetryPolicy,
    *,
    now: float,
    rng: random.Random,
) -> float:
    """Seconds to wait before retry number ``attempt + 1`` (``attempt`` counts retries so far).

    On a 429 Okta's own hint wins. The hint is ignored for every other status: Okta sends
    ``X-Rate-Limit-Reset`` on nearly every response, and it describes the rate-limit window, not
    when a failing server will recover. Without a hint the wait is ``base_delay * 2**attempt`` up
    to ``max_delay``; with jitter it lands in the upper half of that range, so a retry never
    fires immediately.
    """
    if response is not None and response.status_code == 429:
        hint = response.headers.get("retry-after")
        if hint:
            seconds = _from_retry_after(hint.strip(), now)
            if seconds is not None:
                return seconds
        reset = response.headers.get("x-rate-limit-reset")
        if reset:
            seconds = _from_rate_limit_reset(reset.strip(), now)
            if seconds is not None:
                return seconds
    ceiling = float(min(policy.max_delay, policy.base_delay * (2.0**attempt)))
    if not policy.jitter:
        return ceiling
    return ceiling / 2 + rng.uniform(0, ceiling / 2)
