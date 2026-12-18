"""The Azure Service Bus carrier: one scheduled message for each timer.

The message body holds only ``event_type``, ``onboarding_id`` and ``dedupe_key`` (ids, never a name
or an email). Its ``message_id`` is the dedupe key, so with duplicate detection on in the queue a
repeated publish (the executor retries a send that failed after the row was saved) is dropped by
Service Bus; if it is not on, the event door still counts the key once. The timer-listener service
(``services/mckesson-onboard-timer-listener``) receives the message at ``due_at`` and posts it to
``POST /events``.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Awaitable, Callable
from datetime import datetime
from typing import Any, Protocol

from azure.servicebus import ServiceBusMessage
from azure.servicebus.aio import ServiceBusClient
from mckesson_logging import get_logger

from app.carriers import ScheduledTimer, TimerCarrier
from app.config import Settings

log = get_logger(__name__)


MAX_MESSAGE_ID = 128  # Service Bus's limit on a message id
RETRY_ROOM = 8  # the timer-listener appends ":retryNN" to the id of the copy it reschedules


def message_id(dedupe_key: str) -> str:
    """The Service Bus message id for a timer's dedupe key. The key can be up to 200 characters (a
    long clock name makes one), Service Bus allows 128, and the listener adds ``:retryNN``: a long
    key is hashed, so the same key always gives the same id (duplicate detection) and the timer
    is still published. The message body keeps the whole key: the runner's door counts that."""
    if len(dedupe_key) <= MAX_MESSAGE_ID - RETRY_ROOM:
        return dedupe_key
    return "sha256:" + hashlib.sha256(dedupe_key.encode("utf-8")).hexdigest()


class _Sender(Protocol):
    async def schedule_messages(self, message: Any, schedule_time_utc: datetime, /) -> Any: ...


class ServiceBusCarrier:
    def __init__(self, sender: _Sender) -> None:
        self._sender = sender

    async def schedule(self, timer: ScheduledTimer) -> None:
        body = json.dumps(
            {
                "event_type": timer.event_type,
                "onboarding_id": str(timer.onboarding_case_uid),
                "dedupe_key": timer.dedupe_key,
            },
            sort_keys=True,
        )
        message = ServiceBusMessage(
            body, message_id=message_id(timer.dedupe_key), content_type="application/json"
        )
        await self._sender.schedule_messages(message, timer.due_at)


async def open_carrier(settings: Settings) -> tuple[TimerCarrier, Callable[[], Awaitable[None]]]:
    """The carrier the settings name, and the function that closes what it opened. A connection
    string is used only where the settings allowed it (``ENVIRONMENT=local``); everywhere else the
    runner signs in with its managed identity."""
    from app.carriers import NullCarrier

    async def _nothing() -> None:
        return None

    if settings.timer_carrier != "servicebus":
        return NullCarrier(), _nothing
    if settings.servicebus_connection_string:
        client = ServiceBusClient.from_connection_string(settings.servicebus_connection_string)
        credential = None
    else:
        from azure.identity.aio import DefaultAzureCredential

        credential = DefaultAzureCredential()
        client = ServiceBusClient(settings.servicebus_namespace or "", credential)
    sender = client.get_queue_sender(queue_name=settings.servicebus_queue or "")
    log.info("timer_carrier_opened", carrier="servicebus", queue=settings.servicebus_queue)

    async def _close() -> None:
        await sender.close()
        await client.close()
        if credential is not None:
            await credential.close()
        log.info("timer_carrier_closed", carrier="servicebus")

    return ServiceBusCarrier(sender), _close
