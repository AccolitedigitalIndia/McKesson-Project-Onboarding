"""Receiving the timer messages from Service Bus and settling each one by its outcome.

``run_receiver`` is the loop; it knows nothing about HTTP (``handle`` is the handler of
``app.handler``). ``open_receiver`` builds the real Service Bus receiver from the settings: with
the managed identity where deployed, with a connection string only locally.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import re
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime, timedelta
from typing import Any, Protocol

from mckesson_logging import get_logger

from app.config import Settings
from app.handler import Outcome

log = get_logger(__name__)

DEAD_LETTER_REASON = "timer_not_deliverable"  # a fixed word: never the message's own text
RETRY_PROPERTY = "retry"
MAX_MESSAGE_ID = 128  # Service Bus's limit on a message id
MAX_RETRIES = 20  # with the delays below: about four hours of the runner being unreachable
_RETRY_FIRST_SECONDS = 30
_RETRY_CAP_SECONDS = 900

# Called to put a copy of a message back on the queue for later: (message, raw body, attempt).
Reschedule = Callable[[Any, bytes, int], Awaitable[None]]


# only a trailing ":retry<digits>" is ours: a dedupe key may contain ":retry" itself
_RETRY_SUFFIX = re.compile(r":retry\d+$")


def retry_message_id(original_id: object, attempt: int) -> str:
    """The id of the copy for attempt ``attempt``: the original's id (without an earlier
    ``:retryN``) and the attempt. Service Bus caps an id at 128 characters, so a long one is
    hashed (the same original always gives the same copy id, as duplicate detection needs). The
    runner already shortens the ids it publishes (``app/carriers/servicebus.py``)."""
    base = _RETRY_SUFFIX.sub("", str(original_id))
    candidate = f"{base}:retry{attempt}"
    if len(candidate) <= MAX_MESSAGE_ID:
        return candidate
    return f"sha256:{hashlib.sha256(base.encode('utf-8')).hexdigest()}:retry{attempt}"


def retry_delay(attempt: int) -> int:
    """Seconds to wait before attempt ``attempt`` (1-based): 30, 60, 120 ... capped at 15 minutes.
    Abandoning the message instead would redeliver it at once, and Service Bus dead-letters it
    after its MaxDeliveryCount (10) in seconds: an outage of the runner would lose the timers."""
    return min(_RETRY_FIRST_SECONDS * (1 << (attempt - 1)), _RETRY_CAP_SECONDS)


def _attempt(message: Any) -> int:
    """How many times this timer was already put back (the keys may come as bytes)."""
    for key, value in (getattr(message, "application_properties", None) or {}).items():
        name = key.decode() if isinstance(key, bytes) else key
        if name == RETRY_PROPERTY:
            try:
                return int(value)
            except (TypeError, ValueError):
                return 0
    return 0


class _Receiver(Protocol):
    async def receive_messages(self, **kwargs: Any) -> Any: ...
    async def complete_message(self, message: Any, /) -> None: ...
    async def abandon_message(self, message: Any, /) -> None: ...
    async def dead_letter_message(self, message: Any, /, **kwargs: Any) -> None: ...


def _raw(message: Any) -> bytes:
    return b"".join(message.body)


async def _settle(receiver: _Receiver, message: Any, outcome: Outcome) -> None:
    if outcome == "complete":
        await receiver.complete_message(message)
    elif outcome == "retry":
        await receiver.abandon_message(message)
    else:
        await receiver.dead_letter_message(message, reason=DEAD_LETTER_REASON)


async def _retry(
    receiver: _Receiver, message: Any, raw: bytes, reschedule: Reschedule | None
) -> None:
    """The runner could not take the timer now: put a copy back for later and complete this one.
    The copy goes first, so a failure in between delivers the timer twice (the door dedupes by
    key) and never loses it."""
    if reschedule is None:
        await receiver.abandon_message(message)
        return
    attempt = _attempt(message) + 1
    if attempt > MAX_RETRIES:
        log.error("timer_dead_lettered", reason="retries_exhausted", attempts=attempt - 1)
        await _settle(receiver, message, "dead_letter")
        return
    try:
        await reschedule(message, raw, attempt)
    except Exception:
        log.exception("timer_reschedule_failed", attempt=attempt)
        await receiver.abandon_message(message)  # redelivered at once; nothing is lost
        return
    log.warning("timer_retry_scheduled", attempt=attempt, delay_seconds=retry_delay(attempt))
    await receiver.complete_message(message)


async def _process(
    receiver: _Receiver,
    message: Any,
    handle: Callable[[Any], Awaitable[Outcome]],
    reschedule: Reschedule | None,
) -> None:
    try:
        raw = _raw(message)
        body = json.loads(raw)
    except Exception:  # not JSON, or a body that is not bytes (an AMQP value body)
        log.error("timer_dead_lettered", reason="body_not_json")
        await _settle(receiver, message, "dead_letter")
        return
    try:
        outcome = await handle(body)
    except Exception:
        log.exception("timer_handler_failed")
        outcome = "retry"
    if outcome == "retry":
        await _retry(receiver, message, raw, reschedule)
    else:
        await _settle(receiver, message, outcome)


async def run_receiver(
    receiver: _Receiver,
    handle: Callable[[Any], Awaitable[Outcome]],
    stop: asyncio.Event,
    *,
    idle_seconds: float = 5.0,
    batch: int = 1,
    reschedule: Reschedule | None = None,
) -> None:
    """One message at a time (``batch=1``): the lock of a message taken but not yet handled would
    run out behind a slow one, and nothing here renews it."""
    log.info("receiver_started")
    while not stop.is_set():
        try:
            messages = await receiver.receive_messages(
                max_message_count=batch, max_wait_time=idle_seconds
            )
        except Exception:
            log.exception("receive_failed")
            await asyncio.sleep(idle_seconds)
            continue
        for message in messages:
            try:
                await _process(receiver, message, handle, reschedule)
            except Exception:
                # the lock may have expired: Service Bus delivers the message again
                log.exception("settle_failed")
    log.info("receiver_stopped")


async def open_receiver(
    settings: Settings,
) -> tuple[Any, Reschedule, Callable[[], Awaitable[None]]]:
    from azure.servicebus import ServiceBusMessage
    from azure.servicebus.aio import ServiceBusClient

    credential = None
    if settings.servicebus_connection_string is not None:
        client = ServiceBusClient.from_connection_string(
            settings.servicebus_connection_string.get_secret_value()
        )
    else:
        from azure.identity.aio import DefaultAzureCredential

        credential = DefaultAzureCredential()
        client = ServiceBusClient(settings.servicebus_namespace or "", credential)
    queue = settings.servicebus_queue or ""
    receiver = client.get_queue_receiver(queue_name=queue)
    sender = client.get_queue_sender(queue_name=queue)

    async def reschedule(message: Any, raw: bytes, attempt: int) -> None:
        """A copy of the timer for later, with the attempt counted. Its own message id: Service
        Bus drops a message whose id it saw recently (duplicate detection)."""
        copy = ServiceBusMessage(
            raw,
            message_id=retry_message_id(message.message_id, attempt),
            content_type="application/json",
            application_properties={RETRY_PROPERTY: attempt},
        )
        due = datetime.now(UTC) + timedelta(seconds=retry_delay(attempt))
        await sender.schedule_messages(copy, due)

    async def close() -> None:
        await sender.close()
        await receiver.close()
        await client.close()
        if credential is not None:
            await credential.close()

    return receiver, reschedule, close
