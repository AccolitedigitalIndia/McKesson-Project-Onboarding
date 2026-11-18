"""Unit tests for the shared server-side login pieces that need no running app.

The full login flow (redirect, callback, refresh, logout) is exercised through
bff-internal's integration suite; bff-customer has its own cookie-vs-Bearer tests.
"""

from __future__ import annotations

import asyncio
import time

import pytest
from auth_core.session_login import (
    ConfigError,
    InMemorySessionStore,
    Session,
    auth_context_from_session,
    init_session_login,
    install_session_login,
)
from auth_core.session_login import sessions as sessions_module
from auth_core.session_login.settings import load_settings, okta_env_present
from fastapi import FastAPI

_OKTA_VARS = (
    "OKTA_ISSUER",
    "OKTA_CLIENT_ID",
    "OKTA_CLIENT_SECRET",
    "OKTA_REDIRECT_URI",
    "SESSION_COOKIE_NAME",
)


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in _OKTA_VARS:
        monkeypatch.delenv(name, raising=False)


def _session(**overrides: object) -> Session:
    t = time.time()
    values: dict[str, object] = {
        "sub": "00u1",
        "email": "a@example.test",
        "groups": ["g"],
        "access_token": "at",
        "refresh_token": "rt",
        "access_expires_at": t + 3600,
        "created_at": t,
        "last_seen_at": t,
    }
    values.update(overrides)
    return Session(**values)  # type: ignore[arg-type]


def test_store_keeps_only_a_hash_of_the_session_id() -> None:
    store = InMemorySessionStore()
    session_id = store.create(_session())

    assert store.get(session_id) is not None
    assert session_id not in store._sessions  # keyed by hash, not the cookie value
    store.delete(session_id)
    assert store.get(session_id) is None


def test_pending_login_is_single_use_and_expires(monkeypatch: pytest.MonkeyPatch) -> None:
    store = InMemorySessionStore()
    pending = sessions_module.PendingLogin(nonce="n", verifier="v", created_at=time.time())
    store.put_pending("state-1", pending)
    assert store.pop_pending("state-1") is pending
    assert store.pop_pending("state-1") is None  # replay finds nothing

    store.put_pending("state-2", pending)
    monkeypatch.setattr(sessions_module, "now", lambda: time.time() + 700)
    assert store.pop_pending("state-2") is None  # older than the 10 minute window


def test_auth_context_from_session_keeps_the_okta_user_id_and_token() -> None:
    ctx = auth_context_from_session(
        _session(sub="login@example.test", idp_user_id="00uABC", org_id="org-1")
    )
    assert ctx.user_id == "login@example.test"
    assert ctx.link_key == "00uABC"
    assert ctx.org_id == "org-1"
    assert ctx.access_token == "at"
    assert "at" not in repr(ctx)


def test_load_settings_uses_the_callers_default_cookie_name(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("OKTA_ISSUER", "https://o.test/oauth2/default")
    monkeypatch.setenv("OKTA_CLIENT_ID", "id")
    monkeypatch.setenv("OKTA_CLIENT_SECRET", "x")
    monkeypatch.setenv("OKTA_REDIRECT_URI", "http://localhost:5173/auth/callback")
    monkeypatch.setenv("ENVIRONMENT", "local")

    assert load_settings("bff_customer_session").cookie_name == "bff_customer_session"
    monkeypatch.setenv("SESSION_COOKIE_NAME", "custom")
    assert load_settings("bff_customer_session").cookie_name == "custom"


def _app(required: bool) -> FastAPI:
    app = FastAPI()
    install_session_login(app, default_cookie_name="c", required=required)
    return app


def test_optional_login_is_simply_off_when_no_okta_variables_are_set(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("ENVIRONMENT", "production")
    app = _app(required=False)

    asyncio.run(init_session_login(app))  # must not raise

    assert app.state.session_login.settings is None


def test_optional_login_with_partial_okta_config_refuses_to_boot_outside_dev(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("ENVIRONMENT", "production")
    monkeypatch.setenv("OKTA_ISSUER", "https://o.test/oauth2/default")
    assert okta_env_present()
    with pytest.raises(ConfigError):
        asyncio.run(init_session_login(_app(required=False)))


def test_required_login_refuses_to_boot_outside_dev_but_not_in_dev(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("ENVIRONMENT", "production")
    with pytest.raises(ConfigError):
        asyncio.run(init_session_login(_app(required=True)))

    monkeypatch.setenv("ENVIRONMENT", "local")
    app = _app(required=True)
    asyncio.run(init_session_login(app))  # warns and boots with login unconfigured
    assert app.state.session_login.settings is None


def test_init_is_a_no_op_for_an_app_without_login() -> None:
    asyncio.run(init_session_login(FastAPI()))  # must not raise
