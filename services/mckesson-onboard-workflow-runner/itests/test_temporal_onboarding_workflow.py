"""Phase 1 of the Temporal spike, part A: the onboarding loop, with fake activities.

The workflow is real; ``evaluate_and_apply`` and ``execute_action`` are fakes registered under the
real names, so these tests prove the Temporal side only (wake-ups, merging, parallel actions, an
action that gives up, a worker that is away). No database is used. It needs a Temporal server: set
``TEMPORAL_CLI_PATH`` to a ``temporal`` CLI (see ``test_temporal_hello.py``).
"""

from __future__ import annotations

import asyncio
import uuid
from collections.abc import AsyncIterator, Callable
from typing import Any

import pytest_asyncio
from temporalio import activity
from temporalio.client import WorkflowExecutionStatus
from temporalio.exceptions import ApplicationError
from temporalio.testing import WorkflowEnvironment

from app.config import Settings
from app.temporal.client import wake_case
from app.temporal.models import EVALUATE_ACTIVITY, EXECUTE_ACTIVITY, EvaluationResult
from app.temporal.worker import build_worker
from itests.test_temporal_hello import _environment


class Fakes:
    """Scripted activities that record what the workflow asked of them."""

    def __init__(self) -> None:
        self.evaluations: list[str] = []
        self.executions: list[str] = []
        self.running = 0
        self.peak = 0
        self.script: list[EvaluationResult] = []
        self.hold_first: asyncio.Event | None = None
        self.fail: set[str] = set()
        self.fail_evaluations = 0

    def activities(self) -> list[Callable[..., Any]]:
        fakes = self

        @activity.defn(name=EVALUATE_ACTIVITY)
        async def evaluate_and_apply(case_uid: str) -> EvaluationResult:
            fakes.evaluations.append(case_uid)
            if len(fakes.evaluations) <= fakes.fail_evaluations:
                raise ApplicationError("the evaluation failed")
            if len(fakes.evaluations) == 1 and fakes.hold_first is not None:
                await fakes.hold_first.wait()
            return fakes.script.pop(0) if fakes.script else EvaluationResult()

        @activity.defn(name=EXECUTE_ACTIVITY)
        async def execute_action(action_id: str) -> str:
            fakes.running += 1
            fakes.peak = max(fakes.peak, fakes.running)
            try:
                await asyncio.sleep(0.2)
                if action_id in fakes.fail:
                    raise ApplicationError("the send gave up", non_retryable=True)
                fakes.executions.append(action_id)
                return "done"
            finally:
                fakes.running -= 1

        return [evaluate_and_apply, execute_action]


@pytest_asyncio.fixture
async def env() -> AsyncIterator[WorkflowEnvironment]:
    async with await _environment() as environment:
        yield environment


def _settings() -> Settings:
    return Settings(
        database_url="postgresql://x@localhost/db", temporal_task_queue=f"wf-{uuid.uuid4()}"
    )


async def _until(condition: Callable[[], bool], seconds: float = 10.0) -> None:
    deadline = asyncio.get_running_loop().time() + seconds
    while not condition():
        assert asyncio.get_running_loop().time() < deadline, "the condition did not come true"
        await asyncio.sleep(0.05)


async def test_the_actions_of_one_evaluation_run_in_parallel_and_the_case_closes(
    env: WorkflowEnvironment,
) -> None:
    settings, fakes = _settings(), Fakes()
    fakes.script = [EvaluationResult(actions=["ob-1", "ob-2", "ob-3", "ob-4"], closed=True)]
    async with build_worker(env.client, settings, fakes.activities()):
        handle = await wake_case(env.client, settings, "case-a")
        assert await handle.result() == "closed"
    assert sorted(fakes.executions) == ["ob-1", "ob-2", "ob-3", "ob-4"]
    assert fakes.peak == 4  # all four were running at the same time


async def test_wake_ups_that_arrive_during_a_turn_are_merged_into_one_more_look(
    env: WorkflowEnvironment,
) -> None:
    settings, fakes = _settings(), Fakes()
    fakes.hold_first = asyncio.Event()
    fakes.script = [EvaluationResult(), EvaluationResult(closed=True)]
    async with build_worker(env.client, settings, fakes.activities()):
        handle = await wake_case(env.client, settings, "case-b")
        await _until(lambda: len(fakes.evaluations) == 1)  # the first look is under way
        for _ in range(3):  # three events arrive meanwhile
            await wake_case(env.client, settings, "case-b")
        fakes.hold_first.set()
        assert await handle.result() == "closed"
    assert len(fakes.evaluations) == 2  # one more look, not three


async def test_an_idle_case_waits_for_a_wake_up_and_costs_nothing(env: WorkflowEnvironment) -> None:
    settings, fakes = _settings(), Fakes()
    fakes.script = [EvaluationResult(), EvaluationResult(closed=True)]
    async with build_worker(env.client, settings, fakes.activities()):
        handle = await wake_case(env.client, settings, "case-c")
        await _until(lambda: len(fakes.evaluations) == 1)
        await asyncio.sleep(1.0)
        assert len(fakes.evaluations) == 1  # nothing happens until something wakes it
        assert (await handle.describe()).status == WorkflowExecutionStatus.RUNNING
        await wake_case(env.client, settings, "case-c")
        assert await handle.result() == "closed"
    assert len(fakes.evaluations) == 2


async def test_an_action_that_gives_up_does_not_end_the_case(env: WorkflowEnvironment) -> None:
    settings, fakes = _settings(), Fakes()
    fakes.fail = {"ob-bad"}
    fakes.script = [
        EvaluationResult(actions=["ob-ok", "ob-bad"]),
        EvaluationResult(closed=True),
    ]
    async with build_worker(env.client, settings, fakes.activities()):
        handle = await wake_case(env.client, settings, "case-d")
        # the case looks again by itself after the actions: it reads what they did
        assert await handle.result() == "closed"
    assert fakes.executions == ["ob-ok"]
    assert len(fakes.evaluations) == 2


async def test_an_evaluation_that_fails_is_tried_again_after_a_pause(
    env: WorkflowEnvironment,
) -> None:
    settings, fakes = _settings(), Fakes()
    fakes.script = [EvaluationResult(closed=True)]
    fakes.fail_evaluations = 3  # every try of the first look fails (Temporal tries three times)
    async with build_worker(env.client, settings, fakes.activities()):
        handle = await wake_case(env.client, settings, "case-g")
        assert await handle.result() == "closed"
    assert len(fakes.evaluations) == 4  # three failed tries, then the look after the pause


async def test_a_wake_up_sent_while_no_worker_is_running_is_kept(env: WorkflowEnvironment) -> None:
    settings = _settings()
    first, second = Fakes(), Fakes()
    first.script = [EvaluationResult()]
    second.script = [EvaluationResult(closed=True)]
    async with build_worker(env.client, settings, first.activities()):
        handle = await wake_case(env.client, settings, "case-e")
        await _until(lambda: len(first.evaluations) == 1)
    # the worker is gone: the case is waiting, and an event arrives
    await wake_case(env.client, settings, "case-e")
    async with build_worker(env.client, settings, second.activities()):
        assert await handle.result() == "closed"
    assert len(second.evaluations) == 1


async def test_an_event_for_a_finished_case_starts_a_short_new_run(
    env: WorkflowEnvironment,
) -> None:
    settings, fakes = _settings(), Fakes()
    fakes.script = [EvaluationResult(closed=True), EvaluationResult(closed=True)]
    async with build_worker(env.client, settings, fakes.activities()):
        first = await wake_case(env.client, settings, "case-f")
        assert await first.result() == "closed"
        second = await wake_case(env.client, settings, "case-f")
        assert await second.result() == "closed"
    assert first.id == second.id
    assert len(fakes.evaluations) == 2
