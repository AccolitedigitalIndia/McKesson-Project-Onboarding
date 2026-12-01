"""Cookie-session login on bff-customer (server-side Okta flow) next to Bearer auth.

The Okta handshake itself is covered by the shared flow's tests (bff-internal and
auth-core). These tests cover what is specific to bff-customer: a session cookie
authenticates the existing routes, Bearer keeps working, the cookie wins when both
are sent, state-changing cookie requests need a matching Origin, and cookie login
is simply off when Okta is not configured.
"""

from __future__ import annotations

import time

import pytest
from app.main import create_app
from auth_core.session_login import (
    InMemorySessionStore,
    Session,
    Settings,
    install_session_login,
)
from fastapi.testclient import TestClient

ISSUER = "https://customers.okta.test/oauth2/default"
WEB_ORIGIN = "http://localhost:5173"
COOKIE = "bff_customer_session"


def _settings(**overrides: int) -> Settings:
    return Settings(
        issuer=ISSUER,
        client_id="0oa-customer",
        client_secret="not-a-real-secret",
        redirect_uri=f"{WEB_ORIGIN}/auth/callback",
        web_origin=WEB_ORIGIN,
        cookie_secure=False,
        session_idle_seconds=overrides.get("session_idle_seconds", 1800),
        session_absolute_seconds=28800,
        authorize_url=f"{ISSUER}/v1/authorize",
        token_url=f"{ISSUER}/v1/token",
        revoke_url=f"{ISSUER}/v1/revoke",
        jwks_url=f"{ISSUER}/v1/keys",
        cookie_name=COOKIE,
        session_warning_seconds=overrides.get("session_warning_seconds", 300),
    )


def _session(**overrides: object) -> Session:
    t = time.time()
    values: dict[str, object] = {
        "sub": "00u-customer-1",
        "email": "dr.patel@example.test",
        "groups": ["customers"],
        "access_token": "access-token",
        "refresh_token": "refresh-token",
        "access_expires_at": t + 3600,
        "created_at": t,
        "last_seen_at": t,
        "org_id": "org-1",
        "idp_user_id": "00u-customer-1",
        "name": "Dr Patel",
    }
    values.update(overrides)
    return Session(**values)  # type: ignore[arg-type]


@pytest.fixture
def store() -> InMemorySessionStore:
    return InMemorySessionStore()


@pytest.fixture
def client(store: InMemorySessionStore) -> TestClient:
    """A fresh app with cookie login configured (settings injected, no Okta calls)."""
    app = create_app()
    install_session_login(
        app,
        default_cookie_name=COOKIE,
        required=False,
        settings=_settings(),
        store=store,
    )
    return TestClient(app, follow_redirects=False)


def _sign_in(client: TestClient, store: InMemorySessionStore, **overrides: object) -> str:
    session_id = store.create(_session(**overrides))
    client.cookies.set(COOKIE, session_id)
    return session_id


def test_app_defaults_to_its_own_cookie_name() -> None:
    state = create_app().state.session_login
    assert state.default_cookie_name == "bff_customer_session"
    assert state.required is False  # no OKTA_* variables must not stop a Bearer-only deploy


def test_cookie_session_authenticates_existing_routes(
    client: TestClient, store: InMemorySessionStore
) -> None:
    _sign_in(client, store)

    resp = client.get("/auth/whoami")

    assert resp.status_code == 200
    body = resp.json()
    assert body["user_id"] == "00u-customer-1"
    assert body["email"] == "dr.patel@example.test"


def test_auth_me_returns_the_session_identity(
    client: TestClient, store: InMemorySessionStore
) -> None:
    _sign_in(client, store)
    assert client.get("/auth/me").json() == {
        "sub": "00u-customer-1",
        "email": "dr.patel@example.test",
        "name": "Dr Patel",
        "groups": ["customers"],
    }


def test_cookie_session_carries_the_okta_user_id_for_customer_links(
    client: TestClient, store: InMemorySessionStore
) -> None:
    # Customer links are keyed on idp_user_id, so the session must keep it.
    from auth_core.session_login import auth_context_from_session

    ctx = auth_context_from_session(_session(sub="login@example.test", idp_user_id="00uABC"))
    assert ctx.link_key == "00uABC"
    assert ctx.access_token == "access-token"


def test_bearer_still_works_without_a_cookie(
    client: TestClient, mock_jwt_headers: dict[str, str]
) -> None:
    resp = client.get("/auth/whoami", headers=mock_jwt_headers)
    assert resp.status_code == 200
    assert resp.json()["email"] == "qa@example.test"


def test_cookie_wins_when_both_are_sent(
    client: TestClient, store: InMemorySessionStore, mock_jwt_headers: dict[str, str]
) -> None:
    _sign_in(client, store)
    resp = client.get("/auth/whoami", headers=mock_jwt_headers)
    assert resp.json()["email"] == "dr.patel@example.test"


def test_stale_cookie_without_bearer_is_401(client: TestClient) -> None:
    client.cookies.set(COOKIE, "forged-or-expired")
    resp = client.get("/auth/whoami")
    assert resp.status_code == 401
    assert resp.json()["detail"] == "Not authenticated"


def test_stale_cookie_falls_back_to_a_valid_bearer(
    client: TestClient, mock_jwt_headers: dict[str, str]
) -> None:
    client.cookies.set(COOKIE, "forged-or-expired")
    resp = client.get("/auth/whoami", headers=mock_jwt_headers)
    assert resp.status_code == 200
    assert resp.json()["email"] == "qa@example.test"


def test_expired_session_is_rejected(client: TestClient, store: InMemorySessionStore) -> None:
    _sign_in(client, store, last_seen_at=time.time() - 4000)  # past the 1800s idle limit
    assert client.get("/auth/whoami").status_code == 401


def test_cookie_post_needs_a_matching_origin(
    client: TestClient, store: InMemorySessionStore
) -> None:
    _sign_in(client, store)

    # No Origin / wrong Origin: refused before the route (or body validation) runs.
    assert client.post("/onboarding/save", json={}).status_code == 403
    wrong = client.post("/onboarding/save", json={}, headers={"Origin": "https://evil.test"})
    assert wrong.status_code == 403

    # Right Origin: authentication passes and the (empty) body fails validation instead.
    ok = client.post("/onboarding/save", json={}, headers={"Origin": WEB_ORIGIN})
    assert ok.status_code == 422


def test_bearer_post_does_not_need_an_origin(
    client: TestClient, mock_jwt_headers: dict[str, str]
) -> None:
    resp = client.post("/onboarding/save", json={}, headers=mock_jwt_headers)
    assert resp.status_code == 422  # authenticated; only the empty body is invalid


def test_cookie_login_is_off_without_okta_settings(mock_jwt_headers: dict[str, str]) -> None:
    app = create_app()  # login installed but never configured (no settings)
    off = TestClient(app, follow_redirects=False)

    assert off.get("/auth/login").status_code == 503
    assert off.get("/auth/me").status_code == 503
    # Bearer auth is unaffected.
    assert off.get("/auth/whoami", headers=mock_jwt_headers).status_code == 200


# --- Idle timeout: warning window, "Stay signed in", expiry (60s idle, 30s warning) ---


@pytest.fixture
def short_client(store: InMemorySessionStore) -> TestClient:
    app = create_app()
    install_session_login(
        app,
        default_cookie_name=COOKIE,
        required=False,
        settings=_settings(session_idle_seconds=60, session_warning_seconds=30),
        store=store,
    )
    return TestClient(app, follow_redirects=False)


def test_session_status_reports_time_left_and_warning_window_without_extending(
    short_client: TestClient, store: InMemorySessionStore
) -> None:
    idle_for = 40
    session_id = _sign_in(short_client, store, last_seen_at=time.time() - idle_for)
    before = store.get(session_id).last_seen_at  # type: ignore[union-attr]

    body = short_client.get("/auth/session").json()

    assert body["warningSeconds"] == 30
    assert 18 <= body["expiresIn"] <= 20  # 60s idle limit minus 40s idle: inside the warning
    assert body["expiresIn"] <= body["warningSeconds"]
    assert store.get(session_id).last_seen_at == before  # type: ignore[union-attr]  # reading is not activity


def test_stay_signed_in_restarts_the_idle_timer(
    short_client: TestClient, store: InMemorySessionStore
) -> None:
    session_id = _sign_in(short_client, store, last_seen_at=time.time() - 40)

    resp = short_client.post("/auth/session/extend", headers={"Origin": WEB_ORIGIN})

    assert resp.status_code == 200
    assert resp.json()["expiresIn"] >= 58  # back to (nearly) the full 60 seconds
    assert store.get(session_id).last_seen_at > time.time() - 5  # type: ignore[union-attr]
    # and the status the warning polls no longer sits inside the warning window
    assert short_client.get("/auth/session").json()["expiresIn"] > 30


def test_stay_signed_in_needs_a_matching_origin(
    short_client: TestClient, store: InMemorySessionStore
) -> None:
    session_id = _sign_in(short_client, store, last_seen_at=time.time() - 40)
    before = store.get(session_id).last_seen_at  # type: ignore[union-attr]

    assert short_client.post("/auth/session/extend").status_code == 403
    wrong = short_client.post("/auth/session/extend", headers={"Origin": "https://evil.test"})
    assert wrong.status_code == 403
    assert store.get(session_id).last_seen_at == before  # type: ignore[union-attr]


def test_session_ends_at_idle_expiry_and_cannot_be_extended(
    short_client: TestClient, store: InMemorySessionStore
) -> None:
    _sign_in(short_client, store, last_seen_at=time.time() - 61)  # past the 60s idle limit

    assert short_client.get("/auth/session").status_code == 401
    extend = short_client.post("/auth/session/extend", headers={"Origin": WEB_ORIGIN})
    assert extend.status_code == 401
    assert short_client.get("/auth/me").status_code == 401  # the session is gone, not just hidden
