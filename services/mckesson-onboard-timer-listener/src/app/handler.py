"""Passing one timer message on to the runner, and saying what to do with the message.

The message body is ``{"event_type", "onboarding_id", "dedupe_key"}`` (made by the runner's
``ServiceBusCarrier``). It is posted as it is to the runner's ``POST /timer-events`` with this
service's own ``timer-listener`` key. The runner delivers it only if it recorded that timer, and
counts a ``dedupe_key`` once, so a message delivered twice does no harm.

The outcome decides what Service Bus does with the message:

* ``complete``: the runner has the event (202), or already had it (200). Done.
* ``retry``: the runner may accept it later (down, overloaded, or 409: the timer is not recorded
  yet, because the runner publishes the message before its own commit, or the onboarding does not
  exist yet, or a key problem that someone can fix). The message is abandoned and Service Bus
  delivers it again.
* ``dead_letter``: it will never be accepted (the body is not what the runner wrote, or the runner
  refuses it with another 4xx such as 422). It goes to the dead-letter queue to be looked at.

Nothing here logs a body or the key: event type, onboarding id, status and duration only.
"""

from __future__ import annotations

import time
import uuid
from typing import Any, Literal

import httpx
from mckesson_logging import get_logger

from app.config import Settings

log = get_logger(__name__)

Outcome = Literal["complete", "retry", "dead_letter"]

# 4xx answers that a later attempt can turn into 202: a wrong key (rotated), a timer not recorded
# yet or an onboarding that does not exist yet (409), a timeout, throttling.
_RETRYABLE_4XX = frozenset({401, 403, 408, 409, 429})


def _envelope(body: Any) -> dict[str, Any] | None:
    """The runner's timer for this message, or None if the message is not what the runner wrote."""
    if not isinstance(body, dict):
        return None
    event_type, onboarding_id, dedupe_key = (
        body.get("event_type"),
        body.get("onboarding_id"),
        body.get("dedupe_key"),
    )
    if not (isinstance(event_type, str) and isinstance(dedupe_key, str) and event_type):
        return None
    if not dedupe_key or not isinstance(onboarding_id, str):
        return None
    try:
        uuid.UUID(onboarding_id)
    except ValueError:
        return None
    return {"event_type": event_type, "onboarding_id": onboarding_id, "dedupe_key": dedupe_key}


async def deliver(body: Any, *, http: httpx.AsyncClient, settings: Settings) -> Outcome:
    envelope = _envelope(body)
    if envelope is None:
        log.error("timer_dead_lettered", reason="message_not_valid")
        return "dead_letter"
    event_type = envelope["event_type"]
    onboarding_id = envelope["onboarding_id"]
    started = time.perf_counter()
    try:
        response = await http.post(
            f"{settings.runner_url.rstrip('/')}/timer-events",
            json=envelope,
            headers={"X-Service-Token": settings.runner_timer_key.get_secret_value()},
            timeout=settings.runner_timeout_seconds,
        )
    except httpx.HTTPError as exc:
        log.warning(
            "timer_retry_requested",
            event_type=event_type,
            onboarding_id=onboarding_id,
            reason=type(exc).__name__,
            duration_ms=round((time.perf_counter() - started) * 1000, 2),
        )
        return "retry"
    status = response.status_code
    duration_ms = round((time.perf_counter() - started) * 1000, 2)
    if status in (200, 202):
        # what the runner did with it: "accepted", "duplicate", or "ignored" (a cancelled timer)
        try:
            answered = response.json().get("status")
        except (ValueError, AttributeError):
            answered = None
        log.info(
            "timer_forwarded",
            event_type=event_type,
            onboarding_id=onboarding_id,
            status=status,
            duplicate=answered == "duplicate",
            ignored=answered == "ignored",
            duration_ms=duration_ms,
        )
        return "complete"
    if status >= 500 or status in _RETRYABLE_4XX:
        log.warning(
            "timer_retry_requested",
            event_type=event_type,
            onboarding_id=onboarding_id,
            status=status,
            duration_ms=duration_ms,
        )
        return "retry"
    log.error(
        "timer_dead_lettered",
        event_type=event_type,
        onboarding_id=onboarding_id,
        status=status,
        reason="runner_refused",
        duration_ms=duration_ms,
    )
    return "dead_letter"
