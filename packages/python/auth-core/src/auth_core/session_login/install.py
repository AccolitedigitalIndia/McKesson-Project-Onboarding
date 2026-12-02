"""Wire the server-side Okta login into a FastAPI app."""

from __future__ import annotations

import os
from collections.abc import Callable

import httpx
from fastapi import FastAPI, HTTPException

from auth_core.log import get_logger
from auth_core.oidc import is_development_env
from auth_core.session_login.backend import SessionBackend
from auth_core.session_login.deps import SessionLoginState
from auth_core.session_login.memory_backend import InMemoryBackend
from auth_core.session_login.sessions import InMemorySessionStore, SessionStore
from auth_core.session_login.settings import (
    ConfigError,
    Settings,
    load_settings,
    okta_env_present,
    resolve_endpoints,
)

logger = get_logger(__name__)


def _mock_requested() -> bool:
    return os.getenv("SIGNIN_GATEWAY", "").strip().lower() == "mock"


def _default_client_factory() -> httpx.AsyncClient:
    return httpx.AsyncClient(timeout=10.0)


def install_session_login(
    app: FastAPI,
    *,
    default_cookie_name: str,
    required: bool,
    settings: Settings | None = None,
    store: SessionStore | None = None,
    http_client_factory: Callable[[], httpx.AsyncClient] | None = None,
    backend: SessionBackend | None = None,
) -> None:
    """Attach the login state to the app. Call `init_session_login` from the lifespan.

    `settings` is for tests; normally they are loaded from the environment at startup.
    `backend` says where sessions live; without one they live in process memory.
    """
    state = SessionLoginState(
        settings=settings,
        store=store or InMemorySessionStore(),
        http_client_factory=http_client_factory or _default_client_factory,
        default_cookie_name=default_cookie_name,
        required=required,
    )
    state.backend = backend or InMemoryBackend(
        state.store, lambda: _settings_of(state), state.http_client_factory
    )
    app.state.session_login = state


def _settings_of(state: SessionLoginState) -> Settings:
    if state.settings is None:
        raise HTTPException(status_code=503, detail="Authentication is not configured")
    return state.settings


async def init_session_login(app: FastAPI) -> None:
    """Load settings (if not injected) and resolve Okta's endpoints. Run at startup."""
    state: SessionLoginState | None = getattr(app.state, "session_login", None)
    if state is None:
        return  # install_session_login was never called for this app
    if state.settings is None:
        try:
            state.settings = load_settings(state.default_cookie_name)
        except ConfigError as e:
            if not state.required and not okta_env_present() and not _mock_requested():
                # No Okta configuration at all: cookie login is simply off here.
                logger.info("session_login_disabled", reason="no OKTA_* variables set")
            elif is_development_env():
                logger.warning("auth_not_configured", error=str(e))
            else:
                # Outside local dev a half-configured login must stop the boot,
                # not silently serve a broken auth surface.
                raise
    if state.settings is not None and not state.settings.is_mock:
        # Read Okta's endpoints from its discovery document (env overrides win).
        # Outside dev this refuses to boot if they cannot be resolved.
        async with state.http_client_factory() as client:
            state.settings = await resolve_endpoints(client, state.settings)
