"""Choose where sessions live: `SESSION_BACKEND=memory` (default) or `db`.

`memory` is `auth-core`'s in-process login, unchanged. `db` keeps sessions in
`onboard.user_session` through `session-core` and refuses to boot when anything it depends on is
missing: a half-configured `db` mode must not quietly serve a login that cannot work (or, worse,
one that falls back to something weaker).
"""

from __future__ import annotations

import os
from collections.abc import Callable, Mapping
from typing import Any

import httpx
from app.db.engine import get_sessionmaker
from app.logging import get_logger
from app.session_backend.db_backend import SessionCoreBackend
from auth_core.session_login import SessionBackend
from auth_core.session_login.settings import Settings
from fastapi import HTTPException
from session_core.okta import OktaSettings, OktaTokenReader
from session_core.permissions import DbPermissionStore, DbTenantDirectory
from session_core.policy import SessionPolicy
from session_core.sessions import DbSessionStore, SessionService, TokenVault
from session_core.tokens import KeySet, ServiceTokenIssuer
from sqlalchemy.ext.asyncio import AsyncSession

log = get_logger(__name__)

SESSION_BACKEND_ENV = "SESSION_BACKEND"
BACKENDS = ("memory", "db")

# The issuer name this BFF puts in the service tokens it mints. Services check it.
SERVICE_TOKEN_ISSUER = "bff-customer"

_REQUIRED_FOR_DB = {
    "DATABASE_URL": "sessions are kept in the database",
    "SESSION_REFRESH_TOKEN_KEYS": "internal users' Okta refresh token is stored encrypted",
    "SERVICE_TOKEN_PRIVATE_KEY_PEM": "the BFF signs service tokens with it",
    "SERVICE_TOKEN_KID": "services pick the verifying key by this id",
}


def selected_backend(environ: Mapping[str, str] | None = None) -> str:
    env = os.environ if environ is None else environ
    value = (env.get(SESSION_BACKEND_ENV) or "memory").strip().lower()
    if value not in BACKENDS:
        raise RuntimeError(f"{SESSION_BACKEND_ENV} must be one of {', '.join(BACKENDS)}")
    return value


def _seconds(env: Mapping[str, str], name: str, default: int) -> int:
    raw = env.get(name, "").strip()
    try:
        return int(raw) if raw else default
    except ValueError:
        raise RuntimeError(f"{name} must be a whole number of seconds") from None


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
    idle = _seconds(env, "SESSION_IDLE_TIMEOUT_SECONDS", 300)
    warning = _seconds(env, "SESSION_WARNING_SECONDS", 300)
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
) -> SessionBackend | None:
    """The backend for `install_session_login(..., backend=...)`; None keeps the in-memory one."""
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
    issuer = ServiceTokenIssuer(keys, SERVICE_TOKEN_ISSUER, policy)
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
        single_session_per_user=(
            os.environ.get("SESSION_SINGLE_PER_USER", "false").strip().lower() == "true"
        ),
    )


def login_settings_provider(app: Any) -> Callable[[], Settings]:
    """The Okta login settings, which are loaded at start-up (after the backend is built)."""

    def provide() -> Settings:
        settings: Settings | None = app.state.session_login.settings
        if settings is None:
            raise HTTPException(status_code=503, detail="Authentication is not configured")
        return settings

    return provide
