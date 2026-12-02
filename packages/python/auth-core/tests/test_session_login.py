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
    "SIGNIN_GATEWAY",
    "WEB_ORIGIN",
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


# --- mock gateway (local dev without Okta) ----------------------------------


def test_mock_gateway_settings_need_no_okta(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ENVIRONMENT", "local")
    monkeypatch.setenv("SIGNIN_GATEWAY", "mock")
    monkeypatch.setenv("WEB_ORIGIN", "http://localhost:5173/")
    settings = load_settings("bff_customer_session")
    assert settings.is_mock
    assert settings.issuer == "" and settings.token_url == ""
    assert settings.web_origin == "http://localhost:5173"
    assert settings.cookie_name == "bff_customer_session"


def test_mock_gateway_is_refused_outside_dev(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ENVIRONMENT", "staging")
    monkeypatch.setenv("SIGNIN_GATEWAY", "mock")
    monkeypatch.setenv("WEB_ORIGIN", "https://onboard.example.com")
    with pytest.raises(ConfigError, match="only allowed"):
        load_settings()


def test_mock_gateway_needs_a_web_origin(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ENVIRONMENT", "local")
    monkeypatch.setenv("SIGNIN_GATEWAY", "mock")
    with pytest.raises(ConfigError, match="WEB_ORIGIN"):
        load_settings()


def test_unknown_gateway_is_rejected(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SIGNIN_GATEWAY", "auth0")
    with pytest.raises(ConfigError, match="SIGNIN_GATEWAY"):
        load_settings()


def test_mock_settings_skip_okta_discovery(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ENVIRONMENT", "local")
    monkeypatch.setenv("SIGNIN_GATEWAY", "mock")
    monkeypatch.setenv("WEB_ORIGIN", "http://localhost:5173")
    app = FastAPI()

    def no_network() -> object:
        raise AssertionError("the mock gateway must not call Okta")

    install_session_login(
        app,
        default_cookie_name="c",
        required=False,
        http_client_factory=no_network,  # type: ignore[arg-type]
    )
    asyncio.run(init_session_login(app))
    assert app.state.session_login.settings.is_mock


# --- Phase 2 review follow-ups ------------------------------------------------


def test_mock_gateway_refuses_a_non_localhost_origin_even_in_local(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # A shared deploy that somehow runs with ENVIRONMENT=local must not serve the mock sign-in.
    monkeypatch.setenv("ENVIRONMENT", "local")
    monkeypatch.setenv("SIGNIN_GATEWAY", "mock")
    monkeypatch.setenv("WEB_ORIGIN", "https://onboard-dev.example.com")
    with pytest.raises(ConfigError, match="localhost"):
        load_settings()


@pytest.mark.parametrize("environment", ["dev", "development"])
def test_mock_gateway_is_refused_in_a_deployed_dev(
    monkeypatch: pytest.MonkeyPatch, environment: str
) -> None:
    monkeypatch.setenv("ENVIRONMENT", environment)
    monkeypatch.setenv("SIGNIN_GATEWAY", "mock")
    monkeypatch.setenv("WEB_ORIGIN", "http://localhost:5173")
    with pytest.raises(ConfigError, match="only allowed in ENVIRONMENT=local"):
        load_settings()


@pytest.mark.parametrize(
    ("value", "ok"),
    [
        ("http://localhost:5173/login/error?who=staff", True),
        ("https://onboard.example.com/login/error", True),
        ("/login/error", False),
        ("javascript:alert(1)", False),
        ("https://onboard.example.com/login/error#top", False),
    ],
)
def test_redirect_urls_from_config_are_validated(
    monkeypatch: pytest.MonkeyPatch, value: str, ok: bool
) -> None:
    from auth_core.session_login.settings import absolute_url

    monkeypatch.setenv("ENVIRONMENT", "local")
    if ok:
        assert absolute_url("X", value) == value
    else:
        with pytest.raises(ConfigError):
            absolute_url("X", value)


def test_redirect_urls_must_be_https_outside_dev(monkeypatch: pytest.MonkeyPatch) -> None:
    from auth_core.session_login.settings import absolute_url

    monkeypatch.setenv("ENVIRONMENT", "production")
    with pytest.raises(ConfigError, match="https"):
        absolute_url("X", "http://onboard.example.com/login")


def test_session_status_counts_access_expiry_without_a_refresh_token() -> None:
    from auth_core.session_login import session_status
    from auth_core.session_login.settings import Settings

    settings = Settings(
        issuer="",
        client_id="",
        client_secret="",
        redirect_uri="",
        web_origin="http://localhost:5173",
        cookie_secure=False,
        session_idle_seconds=1800,
        session_absolute_seconds=28800,
    )
    status = session_status(
        _session(refresh_token=None, access_expires_at=time.time() + 120), settings
    )
    assert status["idleExpiresIn"] > 1700
    assert status["expiresIn"] <= 60  # 120s minus the 60s refresh skew
