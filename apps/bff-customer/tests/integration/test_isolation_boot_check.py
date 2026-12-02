"""MPL-351 AC4: the app refuses to start where customer isolation cannot work.

Customer isolation (``app.access``) needs the database and is switched off by DEMO_MODE, so outside
ENVIRONMENT=local (an unset ENVIRONMENT counts as production) the app must not boot
without DATABASE_URL, nor with DEMO_MODE on. No database is contacted: only the start-up guard runs.
"""

from __future__ import annotations

import pytest
from app.boot_checks import assert_customer_isolation_configured
from app.main import create_app

_DSN = (
    "postgresql+asyncpg://user:pw@127.0.0.1:1/none"  # never connected to: the guard only reads it
)


@pytest.mark.parametrize("environment", ["production", "staging", ""])
def test_app_refuses_to_start_in_production_without_database(
    monkeypatch: pytest.MonkeyPatch, environment: str
) -> None:
    monkeypatch.setenv("ENVIRONMENT", environment)
    monkeypatch.delenv("MOCK_AUTH", raising=False)
    monkeypatch.delenv("DEMO_MODE", raising=False)
    for blank in (None, "", "   "):
        if blank is None:
            monkeypatch.delenv("DATABASE_URL", raising=False)
        else:
            monkeypatch.setenv("DATABASE_URL", blank)
        with pytest.raises(RuntimeError, match="DATABASE_URL"):
            create_app()


def test_app_refuses_to_start_in_production_with_demo_mode(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("ENVIRONMENT", "production")
    monkeypatch.setenv("DATABASE_URL", _DSN)
    monkeypatch.setenv("DEMO_MODE", "true")
    monkeypatch.delenv("MOCK_AUTH", raising=False)
    with pytest.raises(RuntimeError, match="DEMO_MODE"):
        create_app()
    # The check itself, apart from the older DEMO_MODE/MOCK_AUTH guard that also stops this boot.
    with pytest.raises(RuntimeError, match="DEMO_MODE must not be enabled"):
        assert_customer_isolation_configured()


def test_isolation_boot_check_passes_in_production_with_a_database(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("ENVIRONMENT", "production")
    monkeypatch.setenv("DATABASE_URL", _DSN)
    monkeypatch.delenv("DEMO_MODE", raising=False)
    assert_customer_isolation_configured()


def test_isolation_boot_check_is_silent_in_local(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ENVIRONMENT", "local")
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.setenv("DEMO_MODE", "true")
    assert_customer_isolation_configured()  # no database, DEMO_MODE on: fine here


@pytest.mark.parametrize("environment", ["development", "dev"])
def test_isolation_boot_check_applies_in_a_deployed_dev(
    monkeypatch: pytest.MonkeyPatch, environment: str
) -> None:
    # `dev` is deployed: it needs a database and refuses DEMO_MODE like production does.
    monkeypatch.setenv("ENVIRONMENT", environment)
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.delenv("DEMO_MODE", raising=False)
    with pytest.raises(RuntimeError, match="DATABASE_URL"):
        assert_customer_isolation_configured()
    monkeypatch.setenv("DATABASE_URL", _DSN)
    monkeypatch.setenv("DEMO_MODE", "true")
    with pytest.raises(RuntimeError, match="DEMO_MODE"):
        assert_customer_isolation_configured()
