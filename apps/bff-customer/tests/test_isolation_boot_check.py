"""MPL-351 AC4: the app refuses to start where customer isolation cannot work.

Customer isolation (``app.access``) needs the database, so outside ENVIRONMENT=local (an unset
ENVIRONMENT counts as production) the app must not boot without DATABASE_URL. No database is
contacted: only the start-up guard runs.
"""

from __future__ import annotations

import pytest
from app.boot_checks import (
    OKTA_LIFECYCLE_ENV,
    assert_customer_isolation_configured,
    check_okta_lifecycle_configured,
)
from app.main import create_app

_DSN = (
    "postgresql+asyncpg://user:pw@127.0.0.1:1/none"  # never connected to: the guard only reads it
)


@pytest.mark.parametrize("environment", ["production", "staging", ""])
def test_app_refuses_to_start_in_production_without_database(
    monkeypatch: pytest.MonkeyPatch, environment: str
) -> None:
    monkeypatch.setenv("ENVIRONMENT", environment)
    for blank in (None, "", "   "):
        if blank is None:
            monkeypatch.delenv("DATABASE_URL", raising=False)
        else:
            monkeypatch.setenv("DATABASE_URL", blank)
        with pytest.raises(RuntimeError, match="DATABASE_URL"):
            create_app()


def test_isolation_boot_check_passes_in_production_with_a_database(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("ENVIRONMENT", "production")
    monkeypatch.setenv("DATABASE_URL", _DSN)
    assert_customer_isolation_configured()


def test_isolation_boot_check_is_silent_in_local(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ENVIRONMENT", "local")
    monkeypatch.delenv("DATABASE_URL", raising=False)
    assert_customer_isolation_configured()  # no database: fine here


@pytest.mark.parametrize("environment", ["development", "dev"])
def test_isolation_boot_check_applies_in_a_deployed_dev(
    monkeypatch: pytest.MonkeyPatch, environment: str
) -> None:
    # `dev` is deployed: it needs a database like production does.
    monkeypatch.setenv("ENVIRONMENT", environment)
    monkeypatch.delenv("DATABASE_URL", raising=False)
    with pytest.raises(RuntimeError, match="DATABASE_URL"):
        assert_customer_isolation_configured()
    monkeypatch.setenv("DATABASE_URL", _DSN)
    assert_customer_isolation_configured()


def test_okta_lifecycle_check_names_what_is_missing(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    monkeypatch.setenv("ENVIRONMENT", "production")
    for name in OKTA_LIFECYCLE_ENV:
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("USER_SERVICE_TOKEN", "t")
    assert check_okta_lifecycle_configured() == [
        "INVITATION_SERVICE_URL",
        "INVITATION_SERVICE_API_KEY",
    ]
    assert "okta_lifecycle_config_missing" in caplog.text


def test_okta_lifecycle_check_is_silent_when_configured_or_local(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("ENVIRONMENT", "production")
    for name in OKTA_LIFECYCLE_ENV:
        monkeypatch.setenv(name, "x")
    assert check_okta_lifecycle_configured() == []
    monkeypatch.setenv("ENVIRONMENT", "local")
    monkeypatch.setenv("USER_SERVICE_TOKEN", "")
    assert check_okta_lifecycle_configured() == []
