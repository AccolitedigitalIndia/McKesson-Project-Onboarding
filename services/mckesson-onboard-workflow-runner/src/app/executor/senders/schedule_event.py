"""``schedule_event``: ask for an event to arrive later.

The controller queues it when a step (or an SLA clock) wants a reminder, an expiry or a warning. The
sender does not wait and does not fire anything: it saves the event as ``runtime.scheduled_event``
with its due time. When that time has come the event is delivered through the event door like any
other event (``app.runtime.scheduled.deliver_due``), and the controller responds to it through the
``on_event`` actions that watch for it.

The row's ``idempotency_key`` is the event's dedupe key, so a retry saves one row and the event
arrives once.

TODO(azure-service-bus): this is where the carrier is chosen. Instead of only saving the row,
publish a Service Bus message scheduled for ``due_at`` whose consumer posts the event to ``/events``
with the
same dedupe key. The row stays as the record of what was scheduled; delivering twice is harmless.
Until it is connected the Workflow Runner delivers due events on request.
"""

from __future__ import annotations

import json
import uuid
from datetime import datetime
from typing import Any, Literal

from mckesson_db.workflow_constants import ActionType
from mckesson_logging import get_logger
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import text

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


class ScheduleEventSender(ActionSender):
    action_type = ActionType.SCHEDULE_EVENT
    writes_only_own_transaction = True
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
