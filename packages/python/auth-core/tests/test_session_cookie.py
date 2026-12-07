"""The session cookie: persistent by default, a browser-session cookie when asked."""

from __future__ import annotations

import pytest
from auth_core.session_login.cookies import clear_session_cookie, set_session_cookie
from auth_core.session_login.settings import Settings, load_settings
from starlette.responses import Response

ISSUER = "https://idp.test/oauth2/default"


def _settings(**overrides: object) -> Settings:
    values: dict[str, object] = {
        "issuer": ISSUER,
        "client_id": "0oa",
        "client_secret": "s",
        "redirect_uri": "http://localhost/auth/callback",
        "web_origin": "http://localhost",
        "cookie_name": "bff_session",
        "cookie_secure": False,
        "session_idle_seconds": 1800,
        "session_absolute_seconds": 28800,
    }
    values.update(overrides)
    return Settings(**values)  # type: ignore[arg-type]


def _set_cookie_header(settings: Settings, **kwargs: int) -> str:
    response = Response()
    set_session_cookie(response, settings, "the-session-id", **kwargs)
    return response.headers["set-cookie"].lower()


def test_by_default_the_cookie_lasts_as_long_as_the_session() -> None:
    header = _set_cookie_header(_settings(), max_age=600)
    assert "max-age=600" in header and "httponly" in header and "samesite=lax" in header


def test_without_a_backend_lifetime_the_absolute_timeout_is_used() -> None:
    assert "max-age=28800" in _set_cookie_header(_settings())


def test_a_non_persistent_cookie_has_no_lifetime_so_closing_the_browser_drops_it() -> None:
    header = _set_cookie_header(_settings(session_cookie_persistent=False), max_age=600)
    assert "max-age" not in header and "expires" not in header
    assert "httponly" in header and "samesite=lax" in header  # everything else is unchanged


def test_the_setting_is_read_from_the_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ENVIRONMENT", "local")
    monkeypatch.setenv("OKTA_ISSUER", "https://example.okta.com/oauth2/default")
    monkeypatch.setenv("OKTA_CLIENT_ID", "client")
    monkeypatch.setenv("OKTA_CLIENT_SECRET", "secret")
    monkeypatch.setenv("OKTA_REDIRECT_URI", "http://localhost:5173/auth/callback")
    monkeypatch.setenv("WEB_ORIGIN", "http://localhost:5173")
    monkeypatch.delenv("SESSION_COOKIE_PERSISTENT", raising=False)
    assert load_settings().session_cookie_persistent is True
    monkeypatch.setenv("SESSION_COOKIE_PERSISTENT", "false")
    assert load_settings().session_cookie_persistent is False


def test_signing_out_clears_the_cookie() -> None:
    response = Response()
    clear_session_cookie(response, _settings())
    assert "bff_session=" in response.headers["set-cookie"]
    assert "max-age=0" in response.headers["set-cookie"].lower()
