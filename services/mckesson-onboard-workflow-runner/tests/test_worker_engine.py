"""WORKER_ENGINE: Temporal is the only engine (phase 10). A leftover setting for a removed loop
is refused at start-up: ignoring it would leave a deployment that looks configured but sends
nothing."""

import pytest

from app.config import get_settings

BASE = {
    "DATABASE_URL": "postgresql://x/y",
    "ENVIRONMENT": "dev",
    "WORKER_ADAPTERS": "manual",  # a deployed worker is never left with the mock invitation
    "WORKFLOW_RUNNER_TOKENS": '{"bff-internal": "a-test-key-of-at-least-24-chars"}',
}
REMOVED = ("WORKER_CONSUMER_ENABLED", "WORKER_EXECUTOR_ENABLED", "WORKER_SCHEDULER_ENABLED")


def _env(monkeypatch: pytest.MonkeyPatch, **extra: str) -> None:
    for key in (
        "WORKER_ENGINE",
        "WORKER_TEMPORAL_ENABLED",
        "TEMPORAL_ADOPT_ON_START",
        "TEMPORAL_MAX_CONCURRENT_ACTIVITIES",
        *REMOVED,
    ):
        monkeypatch.delenv(key, raising=False)
    for key, value in {**BASE, **extra}.items():
        monkeypatch.setenv(key, value)


def test_the_engine_setting_turns_temporal_on(monkeypatch: pytest.MonkeyPatch) -> None:
    _env(monkeypatch, WORKER_ENGINE="temporal")
    assert get_settings().temporal_enabled


def test_the_older_flag_still_turns_temporal_on(monkeypatch: pytest.MonkeyPatch) -> None:
    _env(monkeypatch, WORKER_TEMPORAL_ENABLED="true")
    assert get_settings().temporal_enabled


def test_unset_means_the_process_only_serves_http(monkeypatch: pytest.MonkeyPatch) -> None:
    _env(monkeypatch)
    assert not get_settings().temporal_enabled


@pytest.mark.parametrize("name", REMOVED)
def test_a_removed_loop_switched_on_is_refused(monkeypatch: pytest.MonkeyPatch, name: str) -> None:
    _env(monkeypatch, WORKER_ENGINE="temporal", **{name: "true"})
    with pytest.raises(RuntimeError, match="was removed"):
        get_settings()


def test_the_legacy_engine_is_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    _env(monkeypatch, WORKER_ENGINE="legacy")
    with pytest.raises(RuntimeError, match="legacy engine was removed"):
        get_settings()


def test_a_removed_loop_switched_off_is_fine(monkeypatch: pytest.MonkeyPatch) -> None:
    _env(monkeypatch, WORKER_ENGINE="temporal", WORKER_CONSUMER_ENABLED="false")
    assert get_settings().temporal_enabled


def test_adoption_is_on_by_default_and_can_be_switched_off(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _env(monkeypatch, WORKER_ENGINE="temporal")
    assert get_settings().temporal_adopt_on_start
    monkeypatch.setenv("TEMPORAL_ADOPT_ON_START", "false")
    assert not get_settings().temporal_adopt_on_start


def test_the_worker_runs_ten_activities_at_once_unless_told_otherwise(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _env(monkeypatch, WORKER_ENGINE="temporal")
    assert get_settings().temporal_max_concurrent_activities == 10
    monkeypatch.setenv("TEMPORAL_MAX_CONCURRENT_ACTIVITIES", "4")
    assert get_settings().temporal_max_concurrent_activities == 4


@pytest.mark.parametrize("value", ["0", "many"])
def test_a_concurrency_that_is_not_a_positive_number_is_refused(
    monkeypatch: pytest.MonkeyPatch, value: str
) -> None:
    _env(monkeypatch, WORKER_ENGINE="temporal", TEMPORAL_MAX_CONCURRENT_ACTIVITIES=value)
    with pytest.raises(RuntimeError, match="TEMPORAL_MAX_CONCURRENT_ACTIVITIES"):
        get_settings()
