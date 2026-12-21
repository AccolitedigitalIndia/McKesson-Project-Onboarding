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


def test_service_addresses_and_keys_are_checked_at_start_up(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A typo, plain http to a public host and a short key fail at start-up, not at the first call
    (PR 92 review, item 12)."""
    monkeypatch.setenv("CASE_SERVICE_URL", "htp://case-service:8006")
    with pytest.raises(RuntimeError, match="CASE_SERVICE_URL must be an http or https URL"):
        get_settings()
    monkeypatch.setenv("CASE_SERVICE_URL", "http://case.example.com")
    with pytest.raises(RuntimeError, match="CASE_SERVICE_URL must be https"):
        get_settings()
    monkeypatch.setenv("CASE_SERVICE_URL", "http://case-service:8006")
    monkeypatch.setenv("USER_SERVICE_TOKEN", "short")
    with pytest.raises(RuntimeError, match="USER_SERVICE_TOKEN must be at least"):
        get_settings()
    monkeypatch.setenv("USER_SERVICE_TOKEN", "user-service-key-0123456789-abcdef")
    assert get_settings().case_service_url == "http://case-service:8006"
