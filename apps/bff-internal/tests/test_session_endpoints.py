"""login_hint and the session-timeout endpoints used by the 1.9a warning (in-process sessions; no
database needed). These are auth-core's routes, served by the staff BFF and declared public to the
interceptor: each reads the session cookie itself."""

from __future__ import annotations

import time
from typing import Any
from urllib.parse import parse_qs, urlparse

import pytest
from app.main import create_app
from auth_core.session_login import InMemorySessionStore
from auth_core.session_login import sessions as sessions_module
from fastapi.testclient import TestClient
from testing.support import COOKIE, ORIGIN, memory_session, settings

EMAIL = "staff@mckesson.example"


def client_with(signed_in: bool, **settings_overrides: Any) -> TestClient:
    store = InMemorySessionStore()
    client = TestClient(
        create_app(settings=settings(**settings_overrides), store=store), follow_redirects=False
    )
    if signed_in:
        client.cookies.set(COOKIE, memory_session(store, EMAIL))
    return client


# --- login_hint ---------------------------------------------------------------


def test_login_forwards_a_valid_login_hint_to_okta() -> None:
    resp = client_with(False).get("/auth/login", params={"login_hint": EMAIL})
    query = parse_qs(urlparse(resp.headers["location"]).query)
    assert query["login_hint"] == [EMAIL]


@pytest.mark.parametrize("hint", ["not-an-email", "a@b", "x" * 300 + "@mckesson.example"])
def test_login_drops_an_invalid_login_hint(hint: str) -> None:
    resp = client_with(False).get("/auth/login", params={"login_hint": hint})
    assert "login_hint" not in parse_qs(urlparse(resp.headers["location"]).query)


# --- session timeout endpoints ------------------------------------------------


def test_session_status_does_not_count_as_activity(monkeypatch: pytest.MonkeyPatch) -> None:
    client = client_with(True, session_idle_seconds=600, session_warning_seconds=120)
    start = time.time()
    monkeypatch.setattr(sessions_module, "now", lambda: start + 100)
    monkeypatch.setattr("auth_core.session_login.deps.now", lambda: start + 100)
    first = client.get("/auth/session").json()
    assert first["warningSeconds"] == 120
    assert 495 <= first["idleExpiresIn"] <= 500
    monkeypatch.setattr("auth_core.session_login.deps.now", lambda: start + 200)
    second = client.get("/auth/session").json()
    assert second["idleExpiresIn"] < first["idleExpiresIn"]  # reading did not extend it


def test_extend_restarts_the_idle_timer_and_needs_same_origin(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client = client_with(True, session_idle_seconds=600)
    start = time.time()
    monkeypatch.setattr("auth_core.session_login.deps.now", lambda: start + 300)
    assert client.post("/auth/session/extend").status_code == 403
    extended = client.post("/auth/session/extend", headers=ORIGIN).json()
    assert extended["idleExpiresIn"] >= 599


def test_session_status_after_idle_timeout_is_401(monkeypatch: pytest.MonkeyPatch) -> None:
    client = client_with(True, session_idle_seconds=60)
    start = time.time()
    monkeypatch.setattr("auth_core.session_login.deps.now", lambda: start + 61)
    assert client.get("/auth/session").status_code == 401


def test_session_status_is_401_once_a_non_refreshable_token_is_due(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # The session has no refresh token and its access token lasts 3600s; with
    # the default 60s refresh skew it ends at 3540s, even though the idle and
    # absolute timeouts have not passed.
    client = client_with(True, session_idle_seconds=7200)
    start = time.time()
    monkeypatch.setattr("auth_core.session_login.deps.now", lambda: start + 100)
    assert client.get("/auth/session").status_code == 200
    monkeypatch.setattr("auth_core.session_login.deps.now", lambda: start + 3560)
    assert client.get("/auth/session").status_code == 401


# --- callback logging ---------------------------------------------------------


def test_idp_error_text_is_not_logged_verbatim(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level("DEBUG")
    resp = client_with(False).get(
        "/auth/callback", params={"error": "<script>forged log line</script>", "state": "x"}
    )
    assert resp.status_code == 302
    assert "forged log line" not in caplog.text
    assert "other" in caplog.text


def test_known_idp_errors_are_logged(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level("DEBUG")
    client_with(False).get("/auth/callback", params={"error": "access_denied"})
    assert "access_denied" in caplog.text
