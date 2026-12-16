"""WORKER_ENGINE: who drives the cases (phase 9). The same code must never be driven twice."""

import pytest

from app.config import get_settings

BASE = {
    "DATABASE_URL": "postgresql://x/y",
    "ENVIRONMENT": "dev",
    "WORKFLOW_RUNNER_TOKENS": '{"bff-internal": "a-test-key-of-at-least-24-chars"}',
}
LEGACY_ON = {
    "WORKER_CONSUMER_ENABLED": "true",
    "WORKER_EXECUTOR_ENABLED": "true",
    "WORKER_SCHEDULER_ENABLED": "true",
}


def _env(monkeypatch: pytest.MonkeyPatch, **extra: str) -> None:
    for key in (
        "WORKER_ENGINE",
        "WORKER_TEMPORAL_ENABLED",
        *LEGACY_ON,
        "TEMPORAL_ADOPT_ON_START",
    ):
        monkeypatch.delenv(key, raising=False)
    for key, value in {**BASE, **extra}.items():
        monkeypatch.setenv(key, value)


def test_temporal_engine_forces_the_legacy_loops_off(monkeypatch: pytest.MonkeyPatch) -> None:
    _env(monkeypatch, WORKER_ENGINE="temporal", **LEGACY_ON)
    s = get_settings()
    assert s.temporal_enabled
    assert not (s.consumer_enabled or s.executor_enabled or s.scheduler_enabled)


def test_the_scheduler_default_does_not_stay_on_under_temporal(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _env(monkeypatch, WORKER_ENGINE="temporal")  # ENVIRONMENT=dev: the scheduler defaults to on
    assert not get_settings().scheduler_enabled


def test_legacy_engine_keeps_the_flags(monkeypatch: pytest.MonkeyPatch) -> None:
    _env(monkeypatch, WORKER_ENGINE="legacy", **LEGACY_ON)
    s = get_settings()
    assert not s.temporal_enabled
    assert s.consumer_enabled and s.executor_enabled and s.scheduler_enabled


def test_the_old_flag_still_turns_temporal_on(monkeypatch: pytest.MonkeyPatch) -> None:
    _env(monkeypatch, WORKER_TEMPORAL_ENABLED="true", **LEGACY_ON)
    s = get_settings()
    assert s.temporal_enabled and not s.consumer_enabled


def test_contradicting_settings_are_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    _env(monkeypatch, WORKER_ENGINE="legacy", WORKER_TEMPORAL_ENABLED="true")
    with pytest.raises(RuntimeError, match="contradict"):
        get_settings()


def test_an_unknown_engine_is_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    _env(monkeypatch, WORKER_ENGINE="both")
    with pytest.raises(RuntimeError, match="legacy, temporal"):
        get_settings()


def test_adoption_is_on_by_default_and_can_be_switched_off(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _env(monkeypatch, WORKER_ENGINE="temporal")
    assert get_settings().temporal_adopt_on_start
    monkeypatch.setenv("TEMPORAL_ADOPT_ON_START", "false")
    assert not get_settings().temporal_adopt_on_start
