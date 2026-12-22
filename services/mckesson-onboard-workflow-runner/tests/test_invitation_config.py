"""The invitation service settings: set together, sane, required where a mock is dangerous."""

from __future__ import annotations

import pytest

from app.config import get_settings

BASE = {
    "DATABASE_URL": "postgresql://u:p@localhost/db",
    "WORKFLOW_RUNNER_TOKENS": '{"bff-internal": "0123456789012345678901234567"}',
}
INVITE = {
    "INVITATION_SERVICE_URL": "http://invitations.test",
    "INVITATION_SERVICE_API_KEY": "secret-key-0123456789",
}


def settings(monkeypatch: pytest.MonkeyPatch, **env: str):  # type: ignore[no-untyped-def]
    for name in (
        "INVITATION_SERVICE_URL",
        "INVITATION_SERVICE_API_KEY",
        "INVITATION_SERVICE_TIMEOUT_SECONDS",
        "WORKER_ENGINE",
        "WORKER_EXECUTOR_ENABLED",
        "WORKER_ADAPTERS",
        "ENVIRONMENT",
        "WORKER_TEST_UI",
        "INVITATION_AUTO_APPROVE",
    ):
        monkeypatch.delenv(name, raising=False)
    for name, value in {**BASE, **env}.items():
        monkeypatch.setenv(name, value)
    return get_settings()


def test_it_is_off_by_default(monkeypatch: pytest.MonkeyPatch) -> None:
    found = settings(monkeypatch)
    assert found.invitation_service_url == "" and found.invitation_service_api_key == ""


def test_the_url_key_and_timeout_are_read(monkeypatch: pytest.MonkeyPatch) -> None:
    found = settings(monkeypatch, INVITATION_SERVICE_TIMEOUT_SECONDS="12", **INVITE)
    assert found.invitation_service_url == "http://invitations.test"
    assert found.invitation_service_api_key == "secret-key-0123456789"
    assert found.invitation_service_timeout_seconds == 12


def test_the_key_is_not_in_the_repr(monkeypatch: pytest.MonkeyPatch) -> None:
    assert "secret-key" not in repr(settings(monkeypatch, **INVITE))


@pytest.mark.parametrize("missing", ["INVITATION_SERVICE_URL", "INVITATION_SERVICE_API_KEY"])
def test_the_url_and_the_key_come_together(monkeypatch: pytest.MonkeyPatch, missing: str) -> None:
    env = {k: v for k, v in INVITE.items() if k != missing}
    with pytest.raises(RuntimeError, match="set together"):
        settings(monkeypatch, **env)


def test_the_url_must_be_http(monkeypatch: pytest.MonkeyPatch) -> None:
    with pytest.raises(RuntimeError, match="http"):
        settings(
            monkeypatch, INVITATION_SERVICE_URL="invitations.test", INVITATION_SERVICE_API_KEY="k"
        )


def test_one_call_must_end_before_the_send_timeout(monkeypatch: pytest.MonkeyPatch) -> None:
    with pytest.raises(RuntimeError, match="less than"):
        settings(monkeypatch, INVITATION_SERVICE_TIMEOUT_SECONDS="150", **INVITE)


@pytest.mark.parametrize("environment", ["dev", "qa", "prod", ""])
def test_the_executor_without_adapters_or_the_service_is_refused_outside_local(
    monkeypatch: pytest.MonkeyPatch, environment: str
) -> None:
    with pytest.raises(RuntimeError, match="INVITATION_SERVICE_URL is required"):
        settings(monkeypatch, WORKER_ENGINE="temporal", ENVIRONMENT=environment)


def test_a_laptop_may_run_the_mock(monkeypatch: pytest.MonkeyPatch) -> None:
    found = settings(monkeypatch, WORKER_ENGINE="temporal", ENVIRONMENT="local")
    assert found.invitation_service_url == ""


@pytest.mark.parametrize("adapters", ["manual", "simulated"])
def test_manual_and_simulated_adapters_say_they_are_not_real(
    monkeypatch: pytest.MonkeyPatch, adapters: str
) -> None:
    settings(monkeypatch, WORKER_ENGINE="temporal", WORKER_ADAPTERS=adapters, ENVIRONMENT="dev")


def test_with_the_service_configured_the_executor_may_run_anywhere(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    settings(monkeypatch, WORKER_ENGINE="temporal", ENVIRONMENT="prod", **INVITE)


def test_the_bounce_reconciler_is_on_by_default_and_can_be_switched_off(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("BOUNCE_RECONCILE_SECONDS", raising=False)
    assert settings(monkeypatch).bounce_reconcile_seconds == 300.0
    assert settings(monkeypatch, BOUNCE_RECONCILE_SECONDS="60").bounce_reconcile_seconds == 60.0
    assert settings(monkeypatch, BOUNCE_RECONCILE_SECONDS="0").bounce_reconcile_seconds == 0.0
    with pytest.raises(RuntimeError, match="BOUNCE_RECONCILE_SECONDS"):
        settings(monkeypatch, BOUNCE_RECONCILE_SECONDS="-5")


def test_auto_approve_is_off_by_default(monkeypatch: pytest.MonkeyPatch) -> None:
    assert settings(monkeypatch).invitation_auto_approve is False


@pytest.mark.parametrize("environment", ["local", "dev", "development", "qa"])
def test_auto_approve_is_allowed_with_manual_adapters_in_development_and_qa(
    monkeypatch: pytest.MonkeyPatch, environment: str
) -> None:
    found = settings(
        monkeypatch,
        INVITATION_AUTO_APPROVE="true",
        WORKER_ADAPTERS="manual",
        ENVIRONMENT=environment,
    )
    assert found.invitation_auto_approve is True


def test_auto_approve_is_refused_in_production(monkeypatch: pytest.MonkeyPatch) -> None:
    with pytest.raises(RuntimeError, match="INVITATION_AUTO_APPROVE"):
        settings(
            monkeypatch,
            INVITATION_AUTO_APPROVE="true",
            WORKER_ADAPTERS="manual",
            ENVIRONMENT="production",
        )


def test_auto_approve_is_refused_when_the_environment_is_unset(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """An unset ENVIRONMENT counts as production."""
    with pytest.raises(RuntimeError, match="INVITATION_AUTO_APPROVE"):
        settings(monkeypatch, INVITATION_AUTO_APPROVE="true", WORKER_ADAPTERS="manual")


def test_auto_approve_needs_manual_adapters(monkeypatch: pytest.MonkeyPatch) -> None:
    with pytest.raises(RuntimeError, match="WORKER_ADAPTERS=manual"):
        settings(
            monkeypatch,
            INVITATION_AUTO_APPROVE="true",
            WORKER_ADAPTERS="simulated",
            ENVIRONMENT="local",
        )
