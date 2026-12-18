"""The Temporal settings: off by default, read from the environment, and never empty."""

from __future__ import annotations

import pytest

from app.config import get_settings

TOKENS = (
    '{"bff-internal": "0123456789-0123456789-abcd", "event-source": "abcdefghij-abcdefghij-0123"}'
)


@pytest.fixture(autouse=True)
def _base_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DATABASE_URL", "postgresql://x@localhost/db")
    monkeypatch.setenv("WORKFLOW_RUNNER_TOKENS", TOKENS)
    monkeypatch.setenv(
        "WORKER_ADAPTERS", "manual"
    )  # a deployed worker is never left with the mock invitation
    for name in (
        "WORKER_TEMPORAL_ENABLED",
        "TEMPORAL_ADDRESS",
        "TEMPORAL_NAMESPACE",
        "TEMPORAL_TASK_QUEUE",
    ):
        monkeypatch.delenv(name, raising=False)


def test_temporal_is_off_by_default() -> None:
    settings = get_settings()
    assert settings.temporal_enabled is False
    assert settings.temporal_address == "localhost:7233"
    assert settings.temporal_namespace == "default"
    assert settings.temporal_task_queue == "onboarding"


def test_temporal_settings_are_read_from_the_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("WORKER_TEMPORAL_ENABLED", "true")
    monkeypatch.setenv("TEMPORAL_ADDRESS", "temporal.internal:7233")
    monkeypatch.setenv("TEMPORAL_NAMESPACE", "onboarding-dev")
    monkeypatch.setenv("TEMPORAL_TASK_QUEUE", "wf")
    settings = get_settings()
    assert settings.temporal_enabled is True
    assert settings.temporal_address == "temporal.internal:7233"
    assert settings.temporal_namespace == "onboarding-dev"
    assert settings.temporal_task_queue == "wf"


@pytest.mark.parametrize("name", ["TEMPORAL_ADDRESS", "TEMPORAL_NAMESPACE", "TEMPORAL_TASK_QUEUE"])
def test_an_empty_temporal_setting_is_refused(monkeypatch: pytest.MonkeyPatch, name: str) -> None:
    monkeypatch.setenv(name, "  ")
    with pytest.raises(RuntimeError, match=name):
        get_settings()
