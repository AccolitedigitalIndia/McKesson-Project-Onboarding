"""The wake-up helper and the names that cross the Temporal boundary (no server needed)."""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

from temporalio.common import WorkflowIDConflictPolicy

from app.config import Settings
from app.temporal.client import wake_case
from app.temporal.models import EvaluationResult, workflow_id
from app.temporal.workflows import OnboardingWorkflow


class _FakeClient:
    def __init__(self) -> None:
        self.calls: list[tuple[tuple[Any, ...], dict[str, Any]]] = []

    async def start_workflow(self, *args: Any, **kwargs: Any) -> Any:
        self.calls.append((args, kwargs))
        return SimpleNamespace(id=kwargs["id"])


def _settings() -> Settings:
    return Settings(database_url="postgresql://x@localhost/db", temporal_task_queue="q-test")


def test_the_workflow_id_is_the_case_id() -> None:
    assert workflow_id("9f2c") == "case-9f2c"


def test_the_result_defaults_to_nothing_to_do() -> None:
    result = EvaluationResult()
    assert result.actions == [] and result.closed is False


async def test_wake_case_starts_or_signals_with_the_case_id_only() -> None:
    client = _FakeClient()
    handle = await wake_case(client, _settings(), "9f2c")  # type: ignore[arg-type]
    ((args, kwargs),) = client.calls
    assert args == (OnboardingWorkflow.run, "9f2c")  # the only input is the case id
    assert kwargs["id"] == "case-9f2c" == handle.id
    assert kwargs["task_queue"] == "q-test"
    assert kwargs["id_conflict_policy"] is WorkflowIDConflictPolicy.USE_EXISTING
    assert kwargs["start_signal"] == "wake"
    assert "start_signal_args" not in kwargs  # the signal carries nothing
