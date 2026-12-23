"""Workflows.

``HelloWorkflow`` proves the wiring (phase 0). ``OnboardingWorkflow`` is the loop of phase 1: one
per onboarding case, with nothing but the case id as input. It decides nothing about the case
itself: it waits for a wake-up, asks the ``evaluate_and_apply`` activity what to do (which reads the
case from PostgreSQL), runs the actions it returns, and goes back to waiting.
"""

from __future__ import annotations

import asyncio
from datetime import timedelta

from temporalio import workflow
from temporalio.common import RetryPolicy, SearchAttributeKey
from temporalio.exceptions import ActivityError

with workflow.unsafe.imports_passed_through():
    from app.temporal.activities import say_hello
    from app.temporal.models import (
        CASE_STATUS_ATTRIBUTE,
        DELIVER_ACTIVITY,
        EVALUATE_ACTIVITY,
        EXECUTE_ACTIVITY,
        EXECUTE_TIMEOUT_SECONDS,
        JOB_TIMEOUT_SECONDS,
        RUN_JOB_ACTIVITY,
        WAKE_SIGNAL,
        EvaluationResult,
        TimerSpec,
    )

# The status of the case, as a search attribute of the workflow (a column of the Temporal UI list)
CASE_STATUS = SearchAttributeKey.for_keyword(CASE_STATUS_ATTRIBUTE)

# evaluate_and_apply is safe to run again (one transaction, row lock); three tries cover a blip.
EVALUATE_TIMEOUT = timedelta(seconds=60)
EVALUATE_RETRY = RetryPolicy(maximum_attempts=3)
# an evaluation that failed for good (its events stay new): wait, then look again
EVALUATE_FAILURE_PAUSE = timedelta(seconds=5)
# delivering a scheduled event: a transient failure is retried with a growing pause (5 s to 1 min,
# 5 tries), and after that the timer waits a minute before it is started again, so a long outage
# costs one try a minute, not a burst of history events.
DELIVER_RETRY = RetryPolicy(
    initial_interval=timedelta(seconds=5),
    backoff_coefficient=2.0,
    maximum_interval=timedelta(minutes=1),
    maximum_attempts=5,
)
DELIVER_FAILURE_PAUSE = timedelta(minutes=1)
# execute_action: back-off 1 s to 5 min, at most 5 tries. The activity itself dead-letters the
# row on the last try; this policy stops Temporal retrying beyond that.
EXECUTE_TIMEOUT = timedelta(
    seconds=EXECUTE_TIMEOUT_SECONDS
)  # longer than the claim of a row (2 x the send timeout)
MAX_BACKOFF = timedelta(minutes=5)


def execute_retry(result: EvaluationResult) -> RetryPolicy:
    """The retry rule of a case's sends, from its configuration (phase 4): the parameters
    ``outbox_max_attempts`` and ``outbox_retry_base_seconds``, the same ones the executor uses."""
    return RetryPolicy(
        initial_interval=timedelta(seconds=max(1, result.retry_base_seconds)),
        backoff_coefficient=2.0,
        maximum_interval=MAX_BACKOFF,
        maximum_attempts=max(1, result.max_attempts),
    )


# Start a fresh run (carrying nothing: the state is in PostgreSQL) well before history gets large.
MAX_TURNS_PER_RUN = 500


@workflow.defn
class HelloWorkflow:
    @workflow.run
    async def run(self, name: str) -> str:
        return await workflow.execute_activity(
            say_hello, name, start_to_close_timeout=timedelta(seconds=10)
        )


# A scheduled job (packages/python/mckesson-onboard-jobs): one try per tick. A job that fails is
# recorded in onboard.job_run by the job runner and the next tick runs it again; retrying inside a
# tick would only start a second run row for the same failure.
JOB_TIMEOUT = timedelta(seconds=JOB_TIMEOUT_SECONDS)
JOB_RETRY = RetryPolicy(maximum_attempts=1)


@workflow.defn
class ScheduledJobWorkflow:
    """One run of one scheduled job, started by its Temporal Schedule
    (``app.temporal.scheduled_jobs``).

    The input is the job's name and nothing else: what it reads and writes is in PostgreSQL, and
    its settings are the worker's environment. The workflow fails when the job fails, so a failed
    tick shows in the Temporal UI as well as in ``onboard.job_run``."""

    @workflow.run
    async def run(self, job: str) -> dict[str, int]:
        counts: dict[str, int] = await workflow.execute_activity(
            RUN_JOB_ACTIVITY,
            job,
            start_to_close_timeout=JOB_TIMEOUT,
            retry_policy=JOB_RETRY,
        )
        return counts


@workflow.defn
class OnboardingWorkflow:
    """The loop of one onboarding case: wait, evaluate, act."""

    def __init__(self) -> None:
        # a run always starts by evaluating, so a plain start and a start with a wake-up agree,
        # and a run started by continue-as-new cannot lose a wake-up that arrived meanwhile
        self._wake = True
        # one timer per scheduled event, by (id, due time): a moved one is a new timer
        self._timers: dict[tuple[str, str], asyncio.Task[None]] = {}

    @workflow.signal(name=WAKE_SIGNAL)
    def wake(self) -> None:
        """Something changed for this case (an event is stored). Carries nothing: several wake-ups
        that arrive while a turn runs are merged into one more look."""
        self._wake = True

    def _show_status(self, status: str) -> None:
        """Keep the case's status in the workflow's search attributes. Only for a workflow that
        started with them (so the namespace knows the attribute): setting an unknown one would fail
        the workflow task and stop the case."""
        attributes = workflow.info().typed_search_attributes
        current = attributes.get(CASE_STATUS)
        if not status or current is None:  # no status, or it started without the attribute
            return
        if current != status:
            workflow.upsert_search_attributes([CASE_STATUS.value_set(status)])

    def _sync_timers(self, specs: list[TimerSpec]) -> None:
        """Keep exactly the timers the case has open: start new ones, drop those whose event was
        cancelled or moved (a hold, a cancel)."""
        wanted = {(t.id, t.due_at): t for t in specs}
        for key in [k for k in self._timers if k not in wanted]:
            self._timers.pop(key).cancel()
        for key, spec in wanted.items():
            if key not in self._timers:
                self._timers[key] = asyncio.ensure_future(self._fire(key, spec))

    async def _fire(self, key: tuple[str, str], spec: TimerSpec) -> None:
        """Sleep until the event is due, have it delivered, then look at the case again."""
        try:
            wait = spec.seconds
            while True:
                if wait > 0:
                    await workflow.sleep(timedelta(seconds=wait))
                wait = await workflow.execute_activity(
                    DELIVER_ACTIVITY,
                    spec.id,
                    start_to_close_timeout=EVALUATE_TIMEOUT,
                    retry_policy=DELIVER_RETRY,
                )
                if wait <= 0:
                    break
            self._wake = True
        except ActivityError:
            # delivery gave up (the activity itself sets a bad event aside): look at the case again
            workflow.logger.warning("timer_delivery_failed", extra={"scheduled_event_id": spec.id})
            # patched: a running case has no timer here in its history, so replay must not start one
            if workflow.patched("deliver-failure-pause"):
                await workflow.sleep(DELIVER_FAILURE_PAUSE)
            self._wake = True
        finally:
            self._timers.pop(key, None)

    @workflow.run
    async def run(self, case_uid: str) -> str:
        turns = 0
        while True:
            await workflow.wait_condition(lambda: self._wake)
            self._wake = False
            turns += 1
            try:
                result = await workflow.execute_activity(
                    EVALUATE_ACTIVITY,
                    case_uid,
                    result_type=EvaluationResult,
                    start_to_close_timeout=EVALUATE_TIMEOUT,
                    retry_policy=EVALUATE_RETRY,
                )
            except ActivityError:
                # the events stay new in PostgreSQL: pause (a durable timer), then look again
                workflow.logger.warning("evaluation_failed", extra={"case_uid": case_uid})
                await workflow.sleep(EVALUATE_FAILURE_PAUSE)
                self._wake = True
                continue
            self._show_status(result.status)
            self._sync_timers(result.timers)
            if result.actions:
                outcomes = await asyncio.gather(
                    *(
                        workflow.execute_activity(
                            EXECUTE_ACTIVITY,
                            action_id,
                            start_to_close_timeout=EXECUTE_TIMEOUT,
                            retry_policy=execute_retry(result),
                        )
                        for action_id in result.actions
                    ),
                    return_exceptions=True,
                )
                for action_id, outcome in zip(result.actions, outcomes, strict=True):
                    if isinstance(outcome, ActivityError):
                        # a send that gave up must not end the case: the controller sees the
                        # failure (an event) at the next look and decides
                        workflow.logger.warning(
                            "action_gave_up", extra={"case_uid": case_uid, "action_id": action_id}
                        )
                    elif isinstance(outcome, BaseException):
                        raise outcome
                # what an action did (an answer event, a failure event) is read at the next look
                self._wake = True
            if result.closed:
                self._sync_timers([])
                return "closed"
            if turns >= MAX_TURNS_PER_RUN and not self._wake:
                workflow.continue_as_new(case_uid)
