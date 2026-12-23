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

from integration_core import IntegrationError
from mckesson_db.workflow_constants import ActionType
from mckesson_logging import get_logger
from pydantic import BaseModel, ConfigDict, Field

from app.adapters.base import (
    ADAPTER_ROLE,
    ADAPTER_USER_TYPE,
    AdapterContext,
    AdapterError,
    AdapterOperation,
    AdapterResult,
    HumanTask,
)
from app.adapters.catalog import OperationPolicy, load_policy
from app.adapters.failures import timeout_error, to_executor_error
from app.clients.onboarding_settings import read_settings
from app.errors import ApiError, is_outage
from app.executor.base import ActionSender, PermanentFailure, SendContext
from app.identity import current as current_identity
from app.onboarding_settings_overlay import BUDGET_MARGIN_SECONDS, LookupPlan, lookup_plan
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
    "docusign": "DocuSign",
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


def answer_text(operation_key: str, outcome: str, note: str = "") -> str:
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

    async def _plan(
        self, ctx: SendContext, operation: AdapterOperation, policy: OperationPolicy
    ) -> LookupPlan | None:
        """How to call this lookup: the source's onboarding setting (tries, time per try, wait
        between
        tries), cut down to the send budget. None: the source is switched off. A source with no
        setting (or no settings read at all) gets the catalog timeout (else the environment's), two
        tries."""
        source = operation.key.partition(".")[0]
        setting = None
        if ctx.services.settings_source is not None:
            lookups = (await read_settings(ctx.services.settings_source)).lookups
            setting = next((v for k, v in lookups.items() if k == source), None)
        if setting is None:
            limit = policy.timeout_seconds or ctx.services.adapters.lookup_timeout_seconds
            return LookupPlan(LOOKUP_TRIES, limit, 0.0)
        if not setting.enabled:
            return None
        plan = lookup_plan(setting, ctx.services.send_timeout_seconds)
        if plan.clamped:
            log.warning(
                "lookup_setting_clamped",
                source=source,
                limit_seconds=ctx.services.send_timeout_seconds - BUDGET_MARGIN_SECONDS,
                attempts=plan.attempts,
                timeout_seconds=plan.timeout_seconds,
            )
        return plan

    async def _call_once(
        self,
        ctx: SendContext,
        operation: AdapterOperation,
        adapter_ctx: AdapterContext,
        policy: OperationPolicy,
        began: float,
    ) -> AdapterResult:
        """One call, cut off at the catalog timeout. A framework error or a timeout is raised as the
        executor's own error (retried with a back-off only when the call is idempotent)."""
        try:
            # None (no catalog timeout): the caller's send timeout still ends the call, because
            # outbox.send_one wraps every send in asyncio.timeout(send_timeout_seconds)
            async with asyncio.timeout(policy.timeout_seconds):
                return await operation.call(adapter_ctx)
        except IntegrationError as exc:
            err = to_executor_error(exc, idempotent=policy.idempotent)
            # a PermanentFailure (VendorFailure) is dead-lettered at once: cannot go further
            # (ERROR). Any other (VendorUnavailable) is an attempt the outbox retries (WARNING).
            permanent = isinstance(err, PermanentFailure)
            (log.error if permanent else log.warning)(
                "adapter_call_failed",
                category="integration",
                outcome="failure" if permanent else "retry",
                target_system=operation.key.split(".")[0],
                retry_count=ctx.item.retry_count,
                operation=operation.key,
                error_type=type(exc).__name__,
                code=exc.code,
                status_code=exc.status_code,
                idempotent=policy.idempotent,
                onboarding_case_uid=str(ctx.item.onboarding_case_uid),
                duration_ms=round((time.monotonic() - began) * 1000, 2),
            )
            raise err from None
        except TimeoutError:
            err = timeout_error(idempotent=policy.idempotent)
            permanent = isinstance(err, PermanentFailure)
            (log.error if permanent else log.warning)(
                "adapter_call_timed_out",
                category="integration",
                outcome="failure" if permanent else "retry",
                target_system=operation.key.split(".")[0],
                retry_count=ctx.item.retry_count,
                operation=operation.key,
                timeout_seconds=policy.timeout_seconds,
                idempotent=policy.idempotent,
                onboarding_case_uid=str(ctx.item.onboarding_case_uid),
                duration_ms=round((time.monotonic() - began) * 1000, 2),
            )
            raise err from None

    async def _call_timed(
        self,
        ctx: SendContext,
        operation: AdapterOperation,
        adapter_ctx: AdapterContext,
        plan: LookupPlan,
        began: float,
    ) -> AdapterResult:
        """A lookup: each try is cut off at the plan's timeout (the source's setting, 60 s by
        default: the flow's rule), it is tried ``plan.attempts`` times (two by default) with the
        plan's wait between tries. A system that still does not answer is not an error to retry for
        hours and not a dead letter: the answer is the not-enriched marker and the case goes on to
        the Sales review. Every try asks with the same idempotency key."""
        for attempt in range(1, plan.attempts + 1):
            try:
                async with asyncio.timeout(plan.timeout_seconds):
                    return await operation.call(adapter_ctx)
            except (TimeoutError, AdapterError, IntegrationError) as exc:
                log.warning(
                    "lookup_try_failed",
                    operation=operation.key,
                    attempt=attempt,
                    error_type=type(exc).__name__,
                    onboarding_case_uid=str(ctx.item.onboarding_case_uid),
                    duration_ms=round((time.monotonic() - began) * 1000, 2),
                )
            if attempt < plan.attempts and plan.backoff_seconds > 0:
                await ctx.services.sleep(plan.backoff_seconds)
        log.warning(
            "lookup_not_enriched",
            operation=operation.key,
            onboarding_case_uid=str(ctx.item.onboarding_case_uid),
        )
        return operation.not_enriched()

    async def send(self, ctx: SendContext) -> None:
        operation = ctx.services.adapters.create(self.payload.operation, self.payload.inputs)
        tenants = await current_identity().tenants([ctx.item.tenant_uid])
        if ctx.item.tenant_uid not in tenants:
            raise PermanentFailure("the tenant of the onboarding does not exist")
        tenant_code = tenants[ctx.item.tenant_uid].code
        # what the catalog says: whether the call may be repeated and how long it may take
        policy = await load_policy(operation.key)
        adapter_ctx = AdapterContext(
            ctx.item.tenant_uid,
            tenant_code,
            ctx.item.onboarding_case_uid,
            ctx.session,
            ctx.item.idempotency_key,
            policy.idempotent,
        )
        plan = await self._plan(ctx, operation, policy) if operation.timed else None
        skipped = operation.timed and plan is None  # the source is switched off in the settings
        manual = ctx.services.adapters.manual and not ctx.services.adapters.is_live(operation.key)
        if manual and operation.response_event is not None and not skipped:
            human = operation.human_task(adapter_ctx)
            if human is not None:
                await self._raise_human_task(ctx, operation, human)
                return
        began = time.monotonic()
        if skipped:
            # Onboarding settings: the source is off. Nothing is called; the case goes the
            # not-enriched
            # way to the Sales review, exactly as a system that never answered would.
            log.info(
                "lookup_source_skipped",
                operation=operation.key,
                onboarding_case_uid=str(ctx.item.onboarding_case_uid),
            )
            result = operation.not_enriched()
        else:
            if plan is not None:
                result = await self._call_timed(ctx, operation, adapter_ctx, plan, began)
            else:
                result = await self._call_once(ctx, operation, adapter_ctx, policy, began)
            # the call got an answer. An "error" answer (the system could not look the subject up)
            # becomes an event with status=error and the flow carries on: a degraded success, at
            # WARNING (``answer`` says why). ``failure`` would mean it cannot go further.
            answered_error = result.outcome == "error"
            (log.warning if answered_error else log.info)(
                "adapter_called",
                category="integration",
                outcome="success",
                target_system=operation.key.split(".")[0],
                retry_count=ctx.item.retry_count,
                operation=operation.key,
                answer=result.outcome,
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
                caller_kind="system",
                description=answer_text(operation.key, result.outcome, result.note),
            )
        except ApiError as exc:
            if is_outage(exc):
                raise  # a service was down, not the answer wrong: try again, not counted
            # the answer is refused (a status the event does not take, a field it may not write):
            # a mistake in the configuration, which trying again cannot mend
            raise PermanentFailure(f"the answer was refused: {exc.code}") from None
