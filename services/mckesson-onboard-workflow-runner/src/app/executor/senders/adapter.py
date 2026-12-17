"""``call_adapter``: ask an outside system, and report the answer back as an event.

The payload the controller built: the operation (``hibcc.lookup``) and its inputs. The sender:

1. asks the adapter factory for the operation (none, or inputs that do not fit:
   ``PermanentFailure``);
2. calls it. An ``AdapterError`` (the system could not answer now) is an ordinary failure: the
   executor retries with a backoff;
3. raises the answer as the operation's ``response_event`` through ``accept_event``, with the
   outcome as the ``status`` and the answer as the value of the operation's ``result_field``. That
   is the same door every event uses, so the answer is recorded, stored in the inbox and
   signalled, and the controller reads it like any other event.

The event is accepted in the executor's own transaction (``commit=False``) and the row is marked
done in it, so the answer and the row are saved together. The call itself cannot be part of a
database transaction: a retry after a crash calls the system again, and the event's
``dedupe_key`` (the row's id) makes the answer count once.

Nothing here logs the inputs or the answer: they hold personal data (ADR-0005).
"""

from __future__ import annotations

import asyncio
import time
from typing import Any

from mckesson_db.workflow_constants import ActionType
from mckesson_logging import get_logger
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import text

from app.adapters.base import (
    ADAPTER_ROLE,
    ADAPTER_USER_TYPE,
    AdapterContext,
    AdapterError,
    AdapterOperation,
    AdapterResult,
    HumanTask,
)
from app.errors import ApiError
from app.executor.base import ActionSender, PermanentFailure, SendContext
from app.repository.intake import IntakeRepository
from app.repository.tasks import TaskRepository
from app.runtime.intake import accept_event
from app.schemas import EventIn, Subject

log = get_logger(__name__)


LOOKUP_TRIES = 2  # the call, and one retry

_SYSTEMS = {
    "lexisnexis": "LexisNexis",
    "hibcc": "HIBCC",
    "npi": "NPI registry",
    "document_ai": "Document AI",
    "value_sources": "Value check",
    "onboard": "Onboarding",
}
_OUTCOMES = {
    "found": "found",
    "not_found": "not found",
    "error": "failed",
    "passed": "passed",
    "failed": "failed",
    "created": "done",
    "ignored": "not enriched",
}


def _answer_text(operation_key: str, outcome: str, note: str = "") -> str:
    """What the inbox says about an answer: which system, which call, and what it said
    (``HIBCC lookup answered: not found``), and what it was about if the operation says
    (``Onboarding record start values answered: done (values: address, legal_name)``). The event
    type is the same for every lookup."""
    system, _, operation = operation_key.partition(".")
    name = _SYSTEMS.get(system, system)
    text = f"{name} {operation.replace('_', ' ')} answered: {_OUTCOMES.get(outcome, outcome)}"
    return f"{text} ({note})" if note else text


class CallAdapterPayload(BaseModel):
    model_config = ConfigDict(extra="ignore")

    operation: str = Field(min_length=3)
    inputs: dict[str, Any] = Field(default_factory=dict)


# TODO(adapter): the executor does not read ``config.adapter_operation`` (``default_timeout``,
# ``idempotent``). A lookup is timed by its class (``timed``) and the setting
# ``LOOKUP_TIMEOUT_SECONDS``; any other call is not timed, and a call that is not idempotent (an
# account request, an invitation) must not be retried blindly.
class CallAdapterSender(ActionSender):
    action_type = ActionType.CALL_ADAPTER
    payload_model = CallAdapterPayload
    payload: CallAdapterPayload

    async def _raise_human_task(
        self, ctx: SendContext, operation: AdapterOperation, human: HumanTask
    ) -> None:
        """``manual`` mode: a task for a person in place of the call. Hard-coded in the adapter, so
        it belongs to no step or action. A retry (the row claimed again) finds the task it made.
        Approving it raises the operation's response event (see ``routes/tasks.py``)."""
        repo = TaskRepository(ctx.session)
        if await repo.for_outbox(ctx.item.uid) is not None:
            return
        try:
            await repo.create(
                ctx.item.onboarding_case_uid,
                human.title,
                role=ADAPTER_ROLE,
                user_type=ADAPTER_USER_TYPE,
                context=human.context,
                step_instance_uid=ctx.item.workflow_step_instance_uid,
                outbox_action_uid=ctx.item.uid,
                completion_event_type=operation.response_event,
                completion_event_data=operation.event_data(),
            )
        except LookupError:
            raise PermanentFailure("the onboarding does not exist") from None
        log.info(
            "adapter_task_raised",
            operation=operation.key,
            onboarding_case_uid=str(ctx.item.onboarding_case_uid),
        )

    async def _call_timed(
        self, ctx: SendContext, operation: AdapterOperation, adapter_ctx: AdapterContext
    ) -> AdapterResult:
        """A lookup: each try is cut off at ``lookup_timeout_seconds``, and it is tried twice (the
        flow's "timeout 60 s, one retry"). A system that still does not answer is not an error to
        retry for hours and not a dead letter: the answer is the not-enriched marker and the case
        goes on to the Sales review. Both tries ask with the same idempotency key."""
        limit = ctx.services.adapters.lookup_timeout_seconds
        for attempt in range(1, LOOKUP_TRIES + 1):
            try:
                async with asyncio.timeout(limit):
                    return await operation.call(adapter_ctx)
            except (TimeoutError, AdapterError) as exc:
                log.warning(
                    "lookup_try_failed",
                    operation=operation.key,
                    attempt=attempt,
                    error_type=type(exc).__name__,
                    onboarding_case_uid=str(ctx.item.onboarding_case_uid),
                )
        log.warning(
            "lookup_not_enriched",
            operation=operation.key,
            onboarding_case_uid=str(ctx.item.onboarding_case_uid),
        )
        return operation.not_enriched()

    async def send(self, ctx: SendContext) -> None:
        operation = ctx.services.adapters.create(self.payload.operation, self.payload.inputs)
        tenant_code = (
            await ctx.session.execute(
                text("SELECT tenant_code FROM onboard.tenant WHERE uid = :t"),
                {"t": ctx.item.tenant_uid},
            )
        ).scalar_one()
        adapter_ctx = AdapterContext(
            ctx.item.tenant_uid,
            tenant_code,
            ctx.item.onboarding_case_uid,
            ctx.session,
            ctx.item.idempotency_key,
        )
        if ctx.services.adapters.manual and operation.response_event is not None:
            human = operation.human_task(adapter_ctx)
            if human is not None:
                await self._raise_human_task(ctx, operation, human)
                return
        began = time.monotonic()
        if operation.timed:
            result = await self._call_timed(ctx, operation, adapter_ctx)
        else:
            result = await operation.call(adapter_ctx)
        log.info(
            "adapter_called",
            operation=operation.key,
            outcome=result.outcome,
            onboarding_case_uid=str(ctx.item.onboarding_case_uid),
            duration_ms=round((time.monotonic() - began) * 1000, 2),
        )
        if operation.response_event is None:
            return
        values = {operation.result_field: result.data} if operation.result_field else {}
        try:
            await accept_event(
                IntakeRepository(ctx.session),
                EventIn(
                    event_type=operation.response_event,
                    dedupe_key=f"adapter:{ctx.item.uid}:response",
                    subject=Subject(onboarding_id=ctx.item.onboarding_case_uid),
                    status=result.outcome,
                    values=values,
                    data=operation.event_data(),
                    identifiers=result.identifiers,
                ),
                ctx.services.event_actions,
                commit=False,
                description=_answer_text(operation.key, result.outcome, result.note),
            )
        except ApiError as exc:
            # the answer is refused (a status the event does not take, a field it may not write):
            # a mistake in the configuration, which trying again cannot mend
            raise PermanentFailure(f"the answer was refused: {exc.code}") from None
