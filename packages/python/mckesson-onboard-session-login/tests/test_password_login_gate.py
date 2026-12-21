"""The password sign-in exists only with the flag on AND ENVIRONMENT = dev or qa."""

from __future__ import annotations

import pytest

from session_login.password_login import (
    PasswordLoginNotAllowed,
    enabled,
    environment_allowed,
    flag_on,
)
from session_login.password_login_router import password_login_router


@pytest.mark.parametrize("environment", ["local", "dev", "qa", "DEV", " Qa "])
def test_on_in_dev_and_qa(environment: str) -> None:
    assert enabled({"PASSWORD_LOGIN": "true", "ENVIRONMENT": environment}) is True


@pytest.mark.parametrize("flag", ["", "false", "0", "no", "off", "maybe"])
def test_off_unless_the_flag_says_yes(flag: str) -> None:
    assert enabled({"PASSWORD_LOGIN": flag, "ENVIRONMENT": "dev"}) is False
    assert enabled({"ENVIRONMENT": "dev"}) is False


@pytest.mark.parametrize(
    "environment", ["prod", "production", "stage", "staging", "development", "qa2", ""]
)
def test_the_flag_in_any_other_environment_refuses_to_start(environment: str) -> None:
    with pytest.raises(PasswordLoginNotAllowed):
        enabled({"PASSWORD_LOGIN": "true", "ENVIRONMENT": environment})


def test_the_flag_with_no_environment_refuses_to_start() -> None:
    """An unset ENVIRONMENT counts as production everywhere in this repo."""
    with pytest.raises(PasswordLoginNotAllowed):
        enabled({"PASSWORD_LOGIN": "true"})


def test_the_flag_off_in_production_is_fine() -> None:
    assert enabled({"ENVIRONMENT": "prod"}) is False
    assert enabled({}) is False
    assert flag_on({}) is False
    assert environment_allowed({}) is False


def test_no_router_exists_when_it_is_off(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("PASSWORD_LOGIN", raising=False)
    monkeypatch.setenv("ENVIRONMENT", "prod")
    assert password_login_router(only_user_type="external") is None


def test_the_router_exists_in_dev_and_none_in_prod_with_the_flag(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("PASSWORD_LOGIN", "true")
    monkeypatch.setenv("ENVIRONMENT", "dev")
    router = password_login_router(only_user_type="external")
    assert router is not None
    assert sorted(r.path for r in router.routes) == [  # type: ignore[attr-defined]
        "/auth/password/login",
        "/auth/password/set-password",
        "/auth/password/status",
    ]
    monkeypatch.setenv("ENVIRONMENT", "prod")
    with pytest.raises(PasswordLoginNotAllowed):
        password_login_router(only_user_type="external")


def test_old_failures_lapse_so_they_do_not_add_up_for_ever() -> None:
    from datetime import UTC, datetime, timedelta

    from session_login.password_login import LOCK_DURATION, _recent

    now = datetime(2026, 1, 1, tzinfo=UTC)
    assert _recent(4, None, now) == 0
    assert _recent(4, now - timedelta(minutes=1), now) == 4
    assert _recent(4, now - LOCK_DURATION, now) == 0
    assert _recent(4, now - timedelta(days=30), now) == 0
