"""The two activities of the onboarding workflow, on the code the runner already has.

``evaluate_and_apply(case_uid)`` is the consumer's evaluation for one named onboarding: it locks the
case, reads its new events, runs the controller and writes the Decision in one transaction (the
same ``evaluate_onboarding`` the inbox consumer calls). It returns the ids of the outbox rows that
are ready to send, and whether the case is over. Nothing about the case leaves the activity but ids.

``execute_action(action_id)`` is the executor's send for one named outbox row (the same
``execute_one``). A failed attempt is raised so Temporal retries it with its back-off; a row that
ran out of attempts is dead-lettered by ``execute_one`` (it raises ``executor.call.failed`` for the
controller) and reported, not raised.

These replace ``run_consumer`` and ``run_executor`` when Temporal drives the runner: run only one of
the two sets, never both. Nothing here logs a payload or a value: ids and outcomes only (ADR-0005).
"""

from __future__ import annotations

import uuid
from collections.abc import Callable, Sequence
from typing import Any

from mckesson_logging import get_logger
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from temporalio import activity
from temporalio.exceptions import ApplicationError

from app.executor.factory import SenderFactory
from app.executor.outbox import (
    DEFAULT_MAX_ATTEMPTS,
    DEFAULT_RETRY_BASE_SECONDS,
    claim_one,
    execute_one,
    worker_name,
)
from app.executor.services import ExecutorServices
from app.repository.parameters import whole_number
from app.runtime.inbox import Handler, evaluate_case
from app.runtime.scheduled import deliver_one
from app.temporal.models import (
    DELIVER_ACTIVITY,
    EVALUATE_ACTIVITY,
    EXECUTE_ACTIVITY,
    EvaluationResult,
    TimerSpec,
)

log = get_logger(__name__)

Sessions = async_sessionmaker[AsyncSession]

CLOSED_STATUSES = ("cancelled", "complete")
# Outcomes of ``execute_one`` that end the action (nothing more for Temporal to retry).
FINISHED = ("done", "dead_letter", "cancelled")


class Activities:
    """The activities, holding what they use (a session factory, the senders, the evaluation)."""

    def __init__(
        self,
        sessions: Sessions,
        handler: Handler,
        factory: SenderFactory,
        services: ExecutorServices,
        *,
        send_timeout_seconds: float = 60,
    ) -> None:
        self._sessions = sessions
        self._handler = handler
        self._factory = factory
        self._services = services
        self._send_timeout = send_timeout_seconds
        # a claim outlasts a send by a wide margin, as the executor requires; a retry after a
        # crashed worker (Temporal times the attempt out) finds the claim expired
        self._claim_timeout = int(2 * send_timeout_seconds)

    def all(self) -> Sequence[Callable[..., Any]]:
        return [self.evaluate_and_apply, self.execute_action, self.deliver_scheduled_event]

    @activity.defn(name=EVALUATE_ACTIVITY)
    async def evaluate_and_apply(self, case_uid: str) -> EvaluationResult:
        case = uuid.UUID(case_uid)
        try:
            processed = await evaluate_case(self._sessions, case, self._handler)
        except LookupError as exc:  # the onboarding does not exist: a retry cannot help
            raise ApplicationError(
                "onboarding_missing", type="OnboardingMissing", non_retryable=True
            ) from exc
        if processed is None:
            # another evaluation holds the case (it will read the same events): look again soon
            raise ApplicationError("case_busy", type="CaseBusy")
        async with self._sessions() as session:
            actions = await self._due_actions(session, case)
            status = await session.scalar(
                text("SELECT status FROM runtime.onboarding_case WHERE uid = :c"), {"c": case}
            )
            timers = await self._timers(session, case)
            max_attempts = await whole_number(
                session, "outbox_max_attempts", case, DEFAULT_MAX_ATTEMPTS
            )
            base = await whole_number(
                session, "outbox_retry_base_seconds", case, DEFAULT_RETRY_BASE_SECONDS
            )
        return EvaluationResult(
            actions=[str(a) for a in actions],
            closed=status in CLOSED_STATUSES,
            timers=timers,
            status=str(status or ""),
            max_attempts=max_attempts,
            retry_base_seconds=base,
        )

    async def _timers(self, session: AsyncSession, case: uuid.UUID) -> list[TimerSpec]:
        """The case's scheduled events that have not arrived: one timer each in the workflow."""
        rows = await session.execute(
            text(
                "SELECT uid, due_at::text, greatest(0, extract(epoch FROM due_at - now())) "
                "FROM runtime.scheduled_event WHERE onboarding_case_uid = :c "
                "AND status = 'scheduled' ORDER BY due_at, uid"
            ),
            {"c": case},
        )
        return [TimerSpec(str(r[0]), str(r[1]), float(r[2])) for r in rows]

    async def _due_actions(self, session: AsyncSession, case: uuid.UUID) -> list[uuid.UUID]:
        """The rows of this case that are waiting to be sent: the ones the Decision just queued, and
        any that an earlier turn left (a failed one, a retry of this very turn). A kind with no
        sender, and an adapter operation with no adapter, are left alone (as in ``claim_next``)."""
        rows = await session.execute(
            text(
                "SELECT uid FROM runtime.outbox_action WHERE onboarding_case_uid = :c "
                "AND status IN ('pending', 'failed') AND action_type = ANY(:types) "
                "AND (action_type <> 'call_adapter' OR payload->>'operation' = ANY(:ops)) "
                "ORDER BY created_at, uid"
            ),
            {
                "c": case,
                "types": [t.value for t in self._factory.types],
                "ops": sorted(self._services.adapters.operations),
            },
        )
        return [r[0] for r in rows]

    @activity.defn(name=EXECUTE_ACTIVITY)
    async def execute_action(self, action_id: str) -> str:
        uid = uuid.UUID(action_id)
        async with self._sessions() as session:
            item = await claim_one(session, uid, worker_name(), self._claim_timeout)
            if item is None:
                status = await session.scalar(
                    text("SELECT status FROM runtime.outbox_action WHERE uid = :u"), {"u": uid}
                )
                await session.commit()
                if status is None:
                    raise ApplicationError(
                        "action_missing", type="ActionMissing", non_retryable=True
                    )
                if status in FINISHED:
                    return str(status)  # a retry of an action that already ended
                raise ApplicationError(f"action_{status}", type="ActionBusy")
            await session.commit()
        outcome = await execute_one(
            self._sessions, item, self._factory, self._services, self._send_timeout
        )
        if outcome == "failed":
            raise ApplicationError("action_failed", type="ActionFailed")
        return outcome

    @activity.defn(name=DELIVER_ACTIVITY)
    async def deliver_scheduled_event(self, scheduled_event_id: str) -> float:
        """Raise a scheduled event when its timer has run out. Returns the seconds still to wait
        (0 once it is delivered or gone). The event's dedupe key makes a repeat harmless."""
        return await deliver_one(
            self._sessions, self._services.event_actions, uuid.UUID(scheduled_event_id)
        )
