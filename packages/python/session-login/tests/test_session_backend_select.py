"""SESSION_BACKEND selection and the db-mode boot checks.

No database needed: the backends here are stubs. (The real database backend is tested in
test_db_backend.py.)
"""

from __future__ import annotations

import pytest
from auth_core.session_login.settings import Settings
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from session_login.select import (
    build_session_backend,
    check_db_mode_config,
    effective_warning_seconds,
    selected_backend,
)

COOKIE = "bff_customer_session"
ISSUER = "https://idp.test/oauth2/default"

_FULL_DB_ENV = {
    "SESSION_BACKEND": "db",
    "DATABASE_URL": "postgresql://u:p@localhost:5432/x",
    "SESSION_REFRESH_TOKEN_KEYS": "k",
    "SERVICE_TOKEN_PRIVATE_KEY_PEM": "pem",
    "SERVICE_TOKEN_KID": "k1",
    "SESSION_WARNING_SECONDS": "60",  # must be below the idle timeout (300 s by default)
}


# -- selection and boot checks -----------------------------------------------------------------


def test_the_default_is_db() -> None:
    assert selected_backend({}) == "db"
    assert selected_backend({"SESSION_BACKEND": " ", "ENVIRONMENT": "local"}) == "db"


@pytest.mark.parametrize("environment", ["local", "LOCAL", " local "])
def test_memory_is_allowed_only_in_local(environment: str) -> None:
    assert selected_backend({"SESSION_BACKEND": "memory", "ENVIRONMENT": environment}) == "memory"


@pytest.mark.parametrize(
    "environment", [None, "", "production", "staging", "test", "devel", "dev", "DEV", "development"]
)
def test_memory_refuses_to_boot_outside_local(environment: str | None) -> None:
    env = {"SESSION_BACKEND": "memory"}
    if environment is not None:
        env["ENVIRONMENT"] = environment
    with pytest.raises(RuntimeError, match="SESSION_BACKEND=memory is only allowed"):
        selected_backend(env)


def test_memory_needs_no_database(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SESSION_BACKEND", "memory")
    monkeypatch.setenv("ENVIRONMENT", "local")
    monkeypatch.delenv("DATABASE_URL", raising=False)
    assert selected_backend() == "memory"
    assert (
        build_session_backend(
            lambda: _settings(),
            issuer_name="bff-customer",
            get_sessionmaker=_no_sessionmaker,
        )
        is None
    )  # None keeps auth-core's in-memory


def test_an_unknown_backend_refuses_to_boot() -> None:
    with pytest.raises(RuntimeError, match="SESSION_BACKEND must be one of"):
        selected_backend({"SESSION_BACKEND": "redis"})


def test_db_mode_with_a_complete_config_passes() -> None:
    check_db_mode_config(_FULL_DB_ENV)


@pytest.mark.parametrize(
    "missing", ["DATABASE_URL", "SESSION_REFRESH_TOKEN_KEYS", "SERVICE_TOKEN_PRIVATE_KEY_PEM"]
)
def test_db_mode_refuses_to_boot_when_a_dependency_is_missing(missing: str) -> None:
    env = {k: v for k, v in _FULL_DB_ENV.items() if k != missing}
    with pytest.raises(RuntimeError, match=missing):
        check_db_mode_config(env)


def test_db_mode_boots_with_the_default_timeouts() -> None:
    # Neither timeout set: idle defaults to 300 s and the warning is derived below it.
    env = {k: v for k, v in _FULL_DB_ENV.items() if k != "SESSION_WARNING_SECONDS"}
    check_db_mode_config(env)


def test_db_mode_refuses_a_warning_window_not_below_the_idle_timeout() -> None:
    # An explicit warning at or above the idle timeout would show the banner from the first second.
    with pytest.raises(RuntimeError, match="SESSION_WARNING_SECONDS"):
        check_db_mode_config({**_FULL_DB_ENV, "SESSION_WARNING_SECONDS": "300"})
    with pytest.raises(RuntimeError, match="SESSION_WARNING_SECONDS"):
        check_db_mode_config({**_FULL_DB_ENV, "SESSION_IDLE_TIMEOUT_SECONDS": "60"})
    check_db_mode_config({**_FULL_DB_ENV, "SESSION_IDLE_TIMEOUT_SECONDS": "600"})


@pytest.mark.parametrize("name", ["SESSION_WARNING_SECONDS", "SESSION_IDLE_TIMEOUT_SECONDS"])
@pytest.mark.parametrize("bad", ["0", "-5"])
def test_db_mode_refuses_zero_and_negative_timeouts(name: str, bad: str) -> None:
    with pytest.raises(RuntimeError, match=name):
        check_db_mode_config({**_FULL_DB_ENV, name: bad})


@pytest.mark.parametrize("ignored", ["SESSION_IDLE_SECONDS", "SESSION_ABSOLUTE_SECONDS"])
def test_db_mode_refuses_the_in_memory_timeout_variables_instead_of_ignoring_them(
    ignored: str,
) -> None:
    """In db mode these do nothing; a configured timeout must not be silently dropped."""
    with pytest.raises(RuntimeError, match=ignored):
        check_db_mode_config({**_FULL_DB_ENV, ignored: "1800"})


def test_the_warning_default_is_derived_from_the_idle_timeout() -> None:
    assert effective_warning_seconds({}, idle=300) == 60  # a fifth of the idle time
    assert effective_warning_seconds({}, idle=1800) == 300  # capped at the usual five minutes
    assert effective_warning_seconds({}, idle=3) == 1  # never zero
    assert effective_warning_seconds({"SESSION_WARNING_SECONDS": "45"}, idle=300) == 45


def test_db_mode_refuses_dpop() -> None:
    with pytest.raises(RuntimeError, match="DPOP"):
        check_db_mode_config({**_FULL_DB_ENV, "OKTA_DPOP_ENABLED": "true"})


def test_db_mode_refuses_the_mock_sign_in_gateway() -> None:
    # Mock identities have no Okta access token a database session could be built from.
    with pytest.raises(RuntimeError, match="SIGNIN_GATEWAY=mock"):
        check_db_mode_config({**_FULL_DB_ENV, "SIGNIN_GATEWAY": "mock"})
    check_db_mode_config({**_FULL_DB_ENV, "SIGNIN_GATEWAY": "okta"})


def _settings() -> Settings:
    return Settings(
        issuer=ISSUER,
        client_id="0oa",
        client_secret="s",
        redirect_uri="http://localhost/auth/callback",
        web_origin="http://localhost",
        authorize_url=f"{ISSUER}/v1/authorize",
        token_url=f"{ISSUER}/v1/token",
        revoke_url=f"{ISSUER}/v1/revoke",
        jwks_url=f"{ISSUER}/v1/keys",
        cookie_name=COOKIE,
        cookie_secure=False,
        session_idle_seconds=1800,
        session_absolute_seconds=28800,
    )


def _no_sessionmaker() -> async_sessionmaker[AsyncSession]:
    raise AssertionError("the memory backend never touches the database")
