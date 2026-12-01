"""Choose where sessions live: `SESSION_BACKEND=db` (default) or `memory`.

`db` keeps sessions in `onboard.user_session` through `session-core` and refuses to boot when
anything it depends on is missing: a half-configured `db` mode must not quietly serve a login that
cannot work (or, worse, one that falls back to something weaker). `memory` is `auth-core`'s
in-process login, unchanged, for local development and tests only: it is refused unless
`ENVIRONMENT` is `local`, `development` or `dev`.
"""

from __future__ import annotations

import os
from collections.abc import Callable, Mapping
from typing import Any

import httpx
from auth_core.session_login import SessionBackend
from auth_core.session_login.settings import Settings
from fastapi import HTTPException
from onboard_logging import get_logger
from session_core.okta import OktaSettings, OktaTokenReader
from session_core.permissions import DbPermissionStore, DbTenantDirectory
from session_core.policy import SessionPolicy
from session_core.sessions import DbSessionStore, SessionService, TokenVault
from session_core.tokens import KeySet, ServiceTokenIssuer
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from session_login.backend import SessionCoreBackend

log = get_logger(__name__)

SESSION_BACKEND_ENV = "SESSION_BACKEND"
BACKENDS = ("memory", "db")
DEFAULT_BACKEND = "db"
# The only environment where the in-memory login may run: a laptop. "dev" and "development" are
# deployed environments, so they keep their sessions in the database like production.
_MEMORY_ENVIRONMENTS = ("local",)

_REQUIRED_FOR_DB = {
    "DATABASE_URL": "sessions are kept in the database",
    "SESSION_REFRESH_TOKEN_KEYS": "internal users' Okta refresh token is stored encrypted",
    "SERVICE_TOKEN_PRIVATE_KEY_PEM": "the BFF signs service tokens with it",
    "SERVICE_TOKEN_KID": "services pick the verifying key by this id",
}


def selected_backend(environ: Mapping[str, str] | None = None) -> str:
    env = os.environ if environ is None else environ
    value = (env.get(SESSION_BACKEND_ENV) or "").strip().lower() or DEFAULT_BACKEND
    if value not in BACKENDS:
        raise RuntimeError(f"{SESSION_BACKEND_ENV} must be one of {', '.join(BACKENDS)}")
    environment = (env.get("ENVIRONMENT") or "production").strip().lower()
    if value == "memory" and environment not in _MEMORY_ENVIRONMENTS:
        # In-process sessions do not survive a restart and are not shared between replicas: a
        # deployed environment must keep them in the database.
        raise RuntimeError(
            f"{SESSION_BACKEND_ENV}=memory is only allowed with ENVIRONMENT="
            f"{'|'.join(_MEMORY_ENVIRONMENTS)}: use {SESSION_BACKEND_ENV}=db"
        )
    return value


# The web app's timeout warning, in seconds before the idle timeout, when none is configured.
_DEFAULT_WARNING_SECONDS = 300
# In db mode only the SESSION_*_TIMEOUT / MAX_LIFETIME names apply (session-core's policy); these
# belong to the in-memory login and would be silently ignored, so they are refused instead.
_IGNORED_IN_DB_MODE = {
    "SESSION_IDLE_SECONDS": "SESSION_IDLE_TIMEOUT_SECONDS",
    "SESSION_ABSOLUTE_SECONDS": "SESSION_MAX_LIFETIME_SECONDS",
}


def _seconds(env: Mapping[str, str], name: str, default: int) -> int:
    raw = env.get(name, "").strip()
    try:
        value = int(raw) if raw else default
    except ValueError:
        raise RuntimeError(f"{name} must be a whole number of seconds") from None
    if value < 1:
        raise RuntimeError(f"{name} must be at least 1 second")
    return value


def effective_warning_seconds(env: Mapping[str, str], *, idle: int) -> int:
    """The timeout warning window: the configured value, else a fifth of the idle timeout (at most
    five minutes, at least one second), so the defaults always leave it below the idle timeout."""
    if env.get("SESSION_WARNING_SECONDS", "").strip():
        return _seconds(env, "SESSION_WARNING_SECONDS", _DEFAULT_WARNING_SECONDS)
    return max(1, min(_DEFAULT_WARNING_SECONDS, idle // 5))


def check_db_mode_config(environ: Mapping[str, str] | None = None) -> None:
    """Raise `RuntimeError` unless everything `db` mode needs is configured."""
    env = os.environ if environ is None else environ
    missing = [
        f"{name} ({why})" for name, why in _REQUIRED_FOR_DB.items() if not env.get(name, "").strip()
    ]
    if missing:
        raise RuntimeError(f"{SESSION_BACKEND_ENV}=db needs: " + "; ".join(missing))
    if env.get("SIGNIN_GATEWAY", "okta").strip().lower() == "mock":
        # Mock identities carry no verifiable Okta token, which a database session needs.
        raise RuntimeError(f"{SESSION_BACKEND_ENV}=db does not support SIGNIN_GATEWAY=mock")
    for ignored, use in _IGNORED_IN_DB_MODE.items():
        if env.get(ignored, "").strip():
            raise RuntimeError(
                f"{ignored} is not used in {SESSION_BACKEND_ENV}=db mode (it would be silently "
                f"ignored): set {use} instead"
            )
    idle = _seconds(env, "SESSION_IDLE_TIMEOUT_SECONDS", 300)
    warning = effective_warning_seconds(env, idle=idle)
    if warning >= idle:
        # The web app warns when the time left is at or below this, so it would show from the
        # first second of every session.
        raise RuntimeError(
            f"SESSION_WARNING_SECONDS ({warning}) must be below SESSION_IDLE_TIMEOUT_SECONDS "
            f"({idle}) in {SESSION_BACKEND_ENV}=db mode"
        )
    if env.get("OKTA_DPOP_ENABLED", "false").strip().lower() == "true":
        # The database keeps no DPoP key, so a DPoP-bound refresh token could not be used.
        raise RuntimeError(f"{SESSION_BACKEND_ENV}=db does not support OKTA_DPOP_ENABLED=true")


def _default_client_factory() -> httpx.AsyncClient:
    return httpx.AsyncClient(timeout=10.0)


def build_session_backend(
    settings_provider: Callable[[], Settings],
    client_factory: Callable[[], httpx.AsyncClient] | None = None,
    *,
    issuer_name: str,
    get_sessionmaker: Callable[[], async_sessionmaker[AsyncSession]],
    only_user_type: str | None = None,
) -> SessionBackend | None:
    """The backend for `install_session_login(..., backend=...)`; None keeps the in-memory one.

    `issuer_name` is the name this BFF puts in the service tokens it mints (services check it);
    `get_sessionmaker` is the BFF's own database session factory; `only_user_type` limits who may
    sign in (the staff BFF passes `internal`: a customer matches no row there)."""
    name = selected_backend()
    log.info("session_backend_selected", backend=name)
    if name == "memory":
        return None
    check_db_mode_config()

    policy = SessionPolicy.from_env()
    keys = KeySet.from_pem(
        os.environ["SERVICE_TOKEN_PRIVATE_KEY_PEM"].replace("\\n", "\n"),
        os.environ["SERVICE_TOKEN_KID"],
    )
    issuer = ServiceTokenIssuer(keys, issuer_name, policy)
    vault = TokenVault.from_env()

    def service(db: AsyncSession) -> SessionService:
        return SessionService(
            DbSessionStore(db),
            DbPermissionStore(db),
            DbTenantDirectory(db),
            issuer,
            None,
            policy,
            vault,
        )

    return SessionCoreBackend(
        get_sessionmaker(),
        OktaTokenReader(OktaSettings.from_env()),
        service,
        settings_provider,
        client_factory or _default_client_factory,
        policy,
        warning_seconds=effective_warning_seconds(
            os.environ, idle=int(policy.idle_timeout.total_seconds())
        ),
        only_user_type=only_user_type,
    )


def login_settings_provider(app: Any) -> Callable[[], Settings]:
    """The Okta login settings, which are loaded at start-up (after the backend is built)."""

    def provide() -> Settings:
        settings: Settings | None = app.state.session_login.settings
        if settings is None:
            raise HTTPException(status_code=503, detail="Authentication is not configured")
        return settings

    return provide
