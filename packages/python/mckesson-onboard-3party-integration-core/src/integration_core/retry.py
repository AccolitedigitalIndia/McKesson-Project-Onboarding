"""When to retry a vendor call inside the transport and how long to wait. Pure functions.

This is the short, in-process retry for a blip (a dropped connection, one 503). The runner's outbox
retries over minutes on top of it, so the defaults here are small: a call must not hold an executor
slot for long. Total waiting is capped (``RetryPolicy.max_total_wait``); a wait that would overshoot
the cap is not started.
"""

from __future__ import annotations

import random
from dataclasses import dataclass
from datetime import UTC
from email.utils import parsedate_to_datetime

import httpx

# 429 is a rate limit; the 5xx codes are the vendor (or something in front of it) failing for a
# moment. 501 and the other 4xx codes do not get better by waiting.
RETRYABLE_STATUSES = frozenset({429, 500, 502, 503, 504})


@dataclass(frozen=True)
class RetryPolicy:
    """How hard to try inside one call."""

    max_retries: int = 2  # retries after the first attempt, so up to 3 requests
    base_delay: float = 0.5  # seconds before the first retry when the vendor gave no hint
    max_delay: float = 4.0  # ceiling of one exponential wait (not applied to the vendor's own hint)
    max_total_wait: float = 5.0  # all waiting together; request time is not counted
    jitter: bool = True  # spread the exponential wait so callers do not retry in step

    def __post_init__(self) -> None:
        if self.max_retries < 0:
            raise ValueError("max_retries cannot be negative")
        if min(self.base_delay, self.max_delay, self.max_total_wait) < 0:
            raise ValueError("delays cannot be negative")


def worst_case_seconds(attempt_total: float, policy: RetryPolicy) -> float:
    """The longest one call can take: every attempt runs to its ceiling (``attempt_total``, from
    ``Timeouts.total``) and all the retry waiting is used. For checking it against the time the
    caller allows for the whole call, when the host starts."""
    return (policy.max_retries + 1) * attempt_total + policy.max_total_wait


def is_retryable_status(status_code: int) -> bool:
    return status_code in RETRYABLE_STATUSES


def retry_after_seconds(response: httpx.Response | None, *, now: float) -> float | None:
    """What ``Retry-After`` asks for (seconds or an HTTP date), or None."""
    if response is None:
        return None
    value = response.headers.get("retry-after")
    if not value:
        return None
    value = value.strip()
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


def retry_delay(
    response: httpx.Response | None,
    attempt: int,
    policy: RetryPolicy,
    *,
    now: float,
    rng: random.Random,
) -> float:
    """Seconds to wait before retry number ``attempt + 1`` (``attempt`` counts retries so far).

    On a 429 or 503 the vendor's ``Retry-After`` wins. Without a hint the wait is
    ``base_delay * 2**attempt`` up to ``max_delay``; with jitter it lands in the upper half of that
    range, so a retry never fires immediately.
    """
    if response is not None and response.status_code in (429, 503):
        hint = retry_after_seconds(response, now=now)
        if hint is not None:
            return hint
    ceiling = float(min(policy.max_delay, policy.base_delay * (2.0**attempt)))
    if not policy.jitter:
        return ceiling
    return ceiling / 2 + rng.uniform(0, ceiling / 2)
