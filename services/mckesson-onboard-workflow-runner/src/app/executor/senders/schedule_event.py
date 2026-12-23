"""``schedule_event``: ask for an event to arrive later.

The controller queues it when a step (or an SLA clock) wants a reminder, an expiry or a warning. The
sender does not wait and does not fire anything: it saves the event as ``runtime.scheduled_event``
with its due time. When that time has come the event is delivered through the event door like any
other event (``app.runtime.scheduled.deliver_due``), and the controller responds to it through the
``on_event`` actions that watch for it.

The row's ``idempotency_key`` is the event's dedupe key, so a retry saves one row and the event
arrives once.

The carrier (``ctx.services.timers``) is where the delivery is arranged. With Azure Service Bus it
publishes a message scheduled for ``due_at``, and the timer-listener service posts it to
``/timer-events`` with the same dedupe key. The row stays as the record of what was scheduled;
delivering twice is harmless. The message is published **before** the executor commits the row
(the carrier is an outside call that a retry must be able to repeat), so a timer that is due
right away can reach ``/timer-events`` first. That door answers 409 ``timer_not_recorded`` until
the row is visible and the listener tries again later; it never accepts a timer nobody recorded.
The publish runs **every time** the sender runs, not only when the row is new:
if it failed after the row was saved, the executor's retry finds the row already there and must
still publish. Publishing is repeatable because the key is the message id. With the default
(null) carrier nothing is published and the polling scheduler delivers the row.
"""

from __future__ import annotations

import asyncio
import json
import time
import uuid
from datetime import datetime
from typing import Any, Literal

from mckesson_db.workflow_constants import ActionType
from mckesson_logging import get_logger
from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy import text

from app.carriers import ScheduledTimer
from app.executor.base import ActionSender, SendContext

log = get_logger(__name__)

SYSTEM_USER = uuid.UUID("ffffffff-ffff-ffff-ffff-ffffffffffff")


class ScheduleEventPayload(BaseModel):
    model_config = ConfigDict(extra="ignore")

    event_type: str
    due_at: datetime
    data: dict[str, Any] = Field(default_factory=dict)
    # who asked for it: an SLA rule or an SLA clock (by name), or an action written by hand
    source_kind: Literal["step_action", "sla_rule", "sla_clock", "task_clock"] = "step_action"
    source_name: str | None = None

    @field_validator("due_at")
    @classmethod
    def _aware(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("due_at must carry a timezone")
        return value


# The publish runs while the executor's transaction is open (an uncommitted insert and a pooled
# connection are held), so it gets a short time of its own, well under the executor's send timeout:
# a Service Bus that is slow or down must not pin the pool. A timeout is a failed attempt; the
# retry repeats the publish with the same key.
PUBLISH_TIMEOUT_SECONDS = 10.0


class ScheduleEventSender(ActionSender):
    action_type = ActionType.SCHEDULE_EVENT
    # The carrier is an outside call (Service Bus), so a retry must repeat it with the same key.
    writes_only_own_transaction = False
    payload_model = ScheduleEventPayload
    payload: ScheduleEventPayload

    async def send(self, ctx: SendContext) -> None:
        result = await ctx.session.execute(
            text(
                "INSERT INTO runtime.scheduled_event "
                "(created_by, updated_by, tenant_uid, onboarding_case_uid, event_type, due_at, "
                " dedupe_key, data, workflow_step_instance_uid, source_kind, source_name) "
                "VALUES (:sys, :sys, :t, :c, :type, :due, :key, CAST(:data AS jsonb), :inst, "
                ":kind, :sname) "
                "ON CONFLICT (dedupe_key) DO NOTHING RETURNING uid"
            ),
            {
                "sys": SYSTEM_USER,
                "t": ctx.item.tenant_uid,
                "c": ctx.item.onboarding_case_uid,
                "type": self.payload.event_type,
                "due": self.payload.due_at,
                "key": ctx.item.idempotency_key,
                "data": json.dumps(self.payload.data, sort_keys=True),
                "inst": ctx.item.workflow_step_instance_uid,
                "kind": self.payload.source_kind,
                "sname": self.payload.source_name,
            },
        )
        if self.payload.source_kind == "task_clock" and ctx.item.workflow_step_instance_uid:
            # the task may be there already: give it its deadline (the task sender does the same
            # when it is the later of the two)
            await ctx.session.execute(
                text(
                    "UPDATE runtime.task SET due_at = :due WHERE onboarding_case_uid = :c "
                    "AND workflow_step_instance_uid = :i AND clock_name = :n AND due_at IS NULL"
                ),
                {
                    "due": self.payload.due_at,
                    "c": ctx.item.onboarding_case_uid,
                    "i": ctx.item.workflow_step_instance_uid,
                    "n": self.payload.source_name,
                },
            )
        log.info(
            "event_scheduled",
            event_type=self.payload.event_type,
            onboarding_case_uid=str(ctx.item.onboarding_case_uid),
            due_at=self.payload.due_at.isoformat(),
            new=result.first() is not None,
        )
        started = time.perf_counter()
        try:
            await asyncio.wait_for(
                ctx.services.timers.schedule(
                    ScheduledTimer(
                        event_type=self.payload.event_type,
                        onboarding_case_uid=ctx.item.onboarding_case_uid,
                        dedupe_key=ctx.item.idempotency_key,
                        due_at=self.payload.due_at,
                    )
                ),
                PUBLISH_TIMEOUT_SECONDS,
            )
        except TimeoutError:
            log.warning(
                "event_publish_timed_out",
                event_type=self.payload.event_type,
                onboarding_case_uid=str(ctx.item.onboarding_case_uid),
                timeout_seconds=PUBLISH_TIMEOUT_SECONDS,
            )
            raise
        log.info(
            "event_published",
            category="domain_event",
            outcome="success",
            event_type=self.payload.event_type,
            onboarding_case_uid=str(ctx.item.onboarding_case_uid),
            duration_ms=round((time.perf_counter() - started) * 1000, 2),
        )
