"""Receiving the timer messages from Service Bus and settling each one by its outcome.

``run_receiver`` is the loop; it knows nothing about HTTP (``handle`` is the handler of
``app.handler``). ``open_receiver`` builds the real Service Bus receiver from the settings: with
the managed identity where deployed, with a connection string only locally.
"""

from __future__ import annotations

import asyncio
import json
from collections.abc import Awaitable, Callable
from typing import Any, Protocol

from mckesson_logging import get_logger

from app.config import Settings
from app.handler import Outcome

log = get_logger(__name__)

DEAD_LETTER_REASON = "timer_not_deliverable"  # a fixed word: never the message's own text


class _Receiver(Protocol):
    async def receive_messages(self, **kwargs: Any) -> Any: ...
    async def complete_message(self, message: Any, /) -> None: ...
    async def abandon_message(self, message: Any, /) -> None: ...
    async def dead_letter_message(self, message: Any, /, **kwargs: Any) -> None: ...


def _body(message: Any) -> Any:
    return json.loads(b"".join(message.body))


async def _settle(receiver: _Receiver, message: Any, outcome: Outcome) -> None:
    if outcome == "complete":
        await receiver.complete_message(message)
    elif outcome == "retry":
        await receiver.abandon_message(message)
    else:
        await receiver.dead_letter_message(message, reason=DEAD_LETTER_REASON)


async def run_receiver(
    receiver: _Receiver,
    handle: Callable[[Any], Awaitable[Outcome]],
    stop: asyncio.Event,
    *,
    idle_seconds: float = 5.0,
    batch: int = 10,
) -> None:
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
                body = _body(message)
            except ValueError:
                log.warning("timer_dead_lettered", reason="body_not_json")
                await _settle(receiver, message, "dead_letter")
                continue
            try:
                outcome = await handle(body)
            except Exception:
                log.exception("timer_handler_failed")
                outcome = "retry"
            try:
                await _settle(receiver, message, outcome)
            except Exception:
                # the lock may have expired: Service Bus delivers the message again
                log.exception("settle_failed", outcome=outcome)
            if stop.is_set():
                break
    log.info("receiver_stopped")


async def open_receiver(settings: Settings) -> tuple[Any, Callable[[], Awaitable[None]]]:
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
    receiver = client.get_queue_receiver(queue_name=settings.servicebus_queue or "")

    async def close() -> None:
        await receiver.close()
        await client.close()
        if credential is not None:
            await credential.close()

    return receiver, close
