"""The timer carrier: what holds a scheduled event until it is due.

A ``schedule_event`` action saves a ``runtime.scheduled_event`` row (the record) and hands the same
timer to a carrier. The carrier arranges for the event to come back at ``due_at``: with Azure
Service Bus it publishes a scheduled message, and the timer-listener service posts the event to
``POST /events`` when the message becomes visible. The carrier never decides what the event means.

``NullCarrier`` is the default: the row is the only record and the polling scheduler
(``WORKER_SCHEDULER_ENABLED``) delivers it, as before.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import datetime
from typing import Protocol


@dataclass(frozen=True)
class ScheduledTimer:
    """One event to raise later. ``dedupe_key`` is the outbox row's idempotency key: the same key
    is the Service Bus message id and the event's inbox dedupe key, so a repeat counts once."""

    event_type: str
    onboarding_case_uid: uuid.UUID
    dedupe_key: str
    due_at: datetime


class TimerCarrier(Protocol):
    async def schedule(self, timer: ScheduledTimer) -> None:
        """Arrange for the event to arrive at ``due_at``. Raises if it could not be arranged, so
        the executor retries. Calling it again with the same timer is harmless."""
        ...


class NullCarrier:
    """Arranges nothing: the saved row is delivered by the polling scheduler."""

    async def schedule(self, timer: ScheduledTimer) -> None:
        return None
