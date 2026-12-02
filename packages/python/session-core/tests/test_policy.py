from __future__ import annotations

from datetime import timedelta

import pytest

from session_core.errors import AuthConfigError
from session_core.policy import SessionPolicy


def test_defaults() -> None:
    policy = SessionPolicy.from_env({})
    assert policy.idle_timeout == timedelta(seconds=300)
    assert policy.max_lifetime == timedelta(seconds=28800)
    assert policy.role_refresh_interval == timedelta(seconds=900)
    assert policy.service_token_ttl == timedelta(seconds=60)
    assert policy.touch_interval == timedelta(seconds=30)
    assert policy.max_tenants == 50


@pytest.mark.parametrize(
    ("name", "attribute", "value", "expected"),
    [
        ("SESSION_IDLE_TIMEOUT_SECONDS", "idle_timeout", "120", timedelta(seconds=120)),
        ("SESSION_MAX_LIFETIME_SECONDS", "max_lifetime", "3600", timedelta(seconds=3600)),
        ("SESSION_ROLE_REFRESH_SECONDS", "role_refresh_interval", "60", timedelta(seconds=60)),
        ("SERVICE_TOKEN_TTL_SECONDS", "service_token_ttl", "30", timedelta(seconds=30)),
        ("SESSION_TOUCH_INTERVAL_SECONDS", "touch_interval", "10", timedelta(seconds=10)),
        ("SERVICE_TOKEN_MAX_TENANTS", "max_tenants", "5", 5),
    ],
)
def test_each_setting_can_be_overridden(
    name: str, attribute: str, value: str, expected: object
) -> None:
    assert getattr(SessionPolicy.from_env({name: value}), attribute) == expected


def test_a_blank_value_means_the_default() -> None:
    assert SessionPolicy.from_env({"SESSION_IDLE_TIMEOUT_SECONDS": "  "}).idle_timeout == (
        timedelta(seconds=300)
    )


@pytest.mark.parametrize("bad", ["abc", "0", "-5", "1.5"])
def test_a_bad_value_stops_start_up_and_names_the_variable(bad: str) -> None:
    with pytest.raises(AuthConfigError, match="SESSION_IDLE_TIMEOUT_SECONDS"):
        SessionPolicy.from_env({"SESSION_IDLE_TIMEOUT_SECONDS": bad})


def test_a_service_token_may_live_at_most_five_minutes() -> None:
    SessionPolicy.from_env({"SERVICE_TOKEN_TTL_SECONDS": "300"})
    with pytest.raises(AuthConfigError, match="SERVICE_TOKEN_TTL_SECONDS"):
        SessionPolicy.from_env({"SERVICE_TOKEN_TTL_SECONDS": "301"})


def test_idle_timeout_cannot_exceed_the_maximum_lifetime() -> None:
    with pytest.raises(AuthConfigError, match="SESSION_IDLE_TIMEOUT_SECONDS"):
        SessionPolicy.from_env(
            {"SESSION_IDLE_TIMEOUT_SECONDS": "7200", "SESSION_MAX_LIFETIME_SECONDS": "3600"}
        )


def test_the_touch_interval_must_be_shorter_than_the_idle_timeout() -> None:
    with pytest.raises(AuthConfigError, match="SESSION_TOUCH_INTERVAL_SECONDS"):
        SessionPolicy.from_env(
            {"SESSION_TOUCH_INTERVAL_SECONDS": "300", "SESSION_IDLE_TIMEOUT_SECONDS": "300"}
        )
