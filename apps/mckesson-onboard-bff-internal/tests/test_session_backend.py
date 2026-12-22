"""SESSION_BACKEND selection for the staff BFF (no database needed).

`db` is the default and keeps sessions in the database through session-core; `memory` (auth-core's
in-process login, local only) is refused unless ENVIRONMENT is `local` (an unset ENVIRONMENT
counts as production). A half-configured db mode
stops the boot with a message that names what is missing.
"""

from __future__ import annotations

from datetime import timedelta

import pytest
from app.db.engine import dispose_engine
from app.main import create_app
from testing.support import settings

DB_ENV = {
    "DATABASE_URL": "postgresql://u:p@localhost:5432/x",
    "SESSION_REFRESH_TOKEN_KEYS": "k",
    "SERVICE_TOKEN_PRIVATE_KEY_PEM": "pem",
    "SERVICE_TOKEN_KID": "k1",
    "SESSION_WARNING_SECONDS": "60",
}


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in (
        "SESSION_BACKEND",
        "ENVIRONMENT",
        "DATABASE_URL",
        "SESSION_REFRESH_TOKEN_KEYS",
        "SERVICE_TOKEN_PRIVATE_KEY_PEM",
        "SERVICE_TOKEN_KID",
        "SIGNIN_GATEWAY",
    ):
        monkeypatch.delenv(name, raising=False)


@pytest.mark.parametrize("environment", ["production", "staging", "", None])
def test_memory_is_refused_outside_local_development(
    monkeypatch: pytest.MonkeyPatch, environment: str | None
) -> None:
    monkeypatch.setenv("SESSION_BACKEND", "memory")
    if environment is not None:
        monkeypatch.setenv("ENVIRONMENT", environment)
    with pytest.raises(RuntimeError, match="SESSION_BACKEND=memory is only allowed"):
        create_app(settings=settings())


def test_memory_starts_in_local(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SESSION_BACKEND", "memory")
    monkeypatch.setenv("ENVIRONMENT", "local")
    create_app(settings=settings())


@pytest.mark.parametrize("environment", ["development", "dev"])
def test_memory_is_refused_in_deployed_dev(
    monkeypatch: pytest.MonkeyPatch, environment: str
) -> None:
    # "dev" is a deployed environment: staff sessions stay in the database there.
    monkeypatch.setenv("SESSION_BACKEND", "memory")
    monkeypatch.setenv("ENVIRONMENT", environment)
    with pytest.raises(RuntimeError, match="only allowed with ENVIRONMENT=local"):
        create_app(settings=settings())


def test_db_is_the_default_and_a_half_configured_db_mode_stops_the_boot(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("ENVIRONMENT", "production")  # nothing else set
    with pytest.raises(RuntimeError, match=r"SESSION_BACKEND=db needs: .*DATABASE_URL"):
        create_app(settings=settings())


@pytest.mark.parametrize("missing", sorted(set(DB_ENV) - {"SESSION_WARNING_SECONDS"}))
def test_each_db_setting_is_required(monkeypatch: pytest.MonkeyPatch, missing: str) -> None:
    monkeypatch.setenv("ENVIRONMENT", "production")
    for name, value in DB_ENV.items():
        if name != missing:
            monkeypatch.setenv(name, value)
    with pytest.raises(RuntimeError, match=missing):
        create_app(settings=settings())


def _wiring_env() -> dict[str, str]:
    """A complete db-mode environment with real keys, so `create_app` builds the real backend."""
    from cryptography.fernet import Fernet
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric import ec

    pem = (
        ec.generate_private_key(ec.SECP256R1())
        .private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption(),
        )
        .decode()
        .replace("\n", "\n")
    )
    return {
        **DB_ENV,
        "SERVICE_TOKEN_PRIVATE_KEY_PEM": pem,
        "SESSION_REFRESH_TOKEN_KEYS": Fernet.generate_key().decode(),
        "OIDC_ISSUER": "https://idp.test/oauth2/default",
        "OIDC_JWKS_URL": "https://idp.test/oauth2/default/v1/keys",
        "OIDC_AUDIENCE": "api://default",
    }


async def test_db_mode_wires_the_staff_backend(monkeypatch: pytest.MonkeyPatch) -> None:
    """The real wiring of create_app in db mode: session-core's backend, internal users only."""
    from session_login.backend import SessionCoreBackend

    monkeypatch.setenv("ENVIRONMENT", "production")
    for name, value in _wiring_env().items():
        monkeypatch.setenv(name, value)
    try:
        app = create_app(settings=settings())
        backend = app.state.session_login.backend
        assert isinstance(backend, SessionCoreBackend)
        # A customer matches no row at the staff BFF: only internal users sign in.
        assert backend._only_user_type == "internal"
    finally:
        await dispose_engine()  # the app built an engine from the fake URL


async def test_with_no_timeout_settings_staff_idle_out_at_five_minutes_warned_at_sixty_seconds(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """AC3: nothing set means a 300 s idle limit and a warning when 60 s of it remain."""
    monkeypatch.setenv("ENVIRONMENT", "production")
    for name, value in _wiring_env().items():
        monkeypatch.setenv(name, value)
    for name in (
        "SESSION_WARNING_SECONDS",
        "SESSION_IDLE_TIMEOUT_SECONDS",
        "SESSION_MAX_LIFETIME_SECONDS",
    ):
        monkeypatch.delenv(name, raising=False)
    try:
        backend = create_app(settings=settings()).state.session_login.backend
        assert backend._policy.idle_timeout == timedelta(seconds=300)
        assert backend._warning_seconds == 60
    finally:
        await dispose_engine()
