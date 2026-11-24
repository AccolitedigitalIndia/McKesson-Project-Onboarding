"""Staff authorization (1.6 / 1.7 / 1.8), mock McKesson federation, login_hint,
and the session-timeout endpoints used by the 1.9a warning."""

from __future__ import annotations

import re
import time
from typing import Any
from urllib.parse import parse_qs, urlparse

import pytest
from app.main import create_app
from app.mock_federation import load_mock_staff
from app.staff_access import AccessStatus, StaffAccessConfig, evaluate, load_staff_access_config
from auth_core.session_login import ConfigError, InMemorySessionStore, Session, Settings
from auth_core.session_login import sessions as sessions_module
from fastapi.testclient import TestClient

ISSUER = "https://workforce.okta.test/oauth2/default"
WEB_ORIGIN = "http://localhost:5174"
COOKIE = "bff_internal_session"
ORIGIN = {"origin": WEB_ORIGIN}


@pytest.fixture(autouse=True)
def _staff_config(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("STAFF_ACCESS_GROUPS", "OnBoard-Users")
    monkeypatch.setenv("STAFF_ROLE_GROUPS", "OnBoard-Admins:admin,OnBoard-Specialists:specialist")
    monkeypatch.delenv("SIGNIN_GATEWAY", raising=False)


def settings(**overrides: Any) -> Settings:
    values: dict[str, Any] = {
        "issuer": ISSUER,
        "client_id": "0oa-internal",
        "client_secret": "s3cret-value",
        "redirect_uri": f"{WEB_ORIGIN}/auth/callback",
        "web_origin": WEB_ORIGIN,
        "authorize_url": f"{ISSUER}/v1/authorize",
        "token_url": f"{ISSUER}/v1/token",
        "revoke_url": f"{ISSUER}/v1/revoke",
        "jwks_url": f"{ISSUER}/v1/keys",
        "cookie_name": COOKIE,
        "cookie_secure": False,
        "session_idle_seconds": 1800,
        "session_absolute_seconds": 28800,
    }
    values.update(overrides)
    return Settings(**values)


def client_with(groups: list[str] | None, **settings_overrides: Any) -> TestClient:
    store = InMemorySessionStore()
    client = TestClient(
        create_app(settings=settings(**settings_overrides), store=store), follow_redirects=False
    )
    if groups is not None:
        t = time.time()
        session_id = store.create(
            Session(
                sub="00u-staff",
                email="staff@mckesson.example",
                groups=groups,
                access_token="at",
                refresh_token=None,
                access_expires_at=t + 3600,
                created_at=t,
                last_seen_at=t,
                name="Staff Person",
            )
        )
        client.cookies.set(COOKIE, session_id)
    return client


# --- the three layers ---------------------------------------------------------


CONFIG = StaffAccessConfig(
    access_groups=frozenset({"OnBoard-Users"}),
    role_groups={"OnBoard-Admins": "admin", "OnBoard-Specialists": "specialist"},
)


def test_no_access_group_means_no_app_access() -> None:
    assert evaluate(["Other"], CONFIG).status is AccessStatus.NO_APP_ACCESS


def test_access_without_a_role_is_role_pending() -> None:
    assert evaluate(["OnBoard-Users"], CONFIG).status is AccessStatus.ROLE_PENDING


def test_access_with_roles_is_granted() -> None:
    result = evaluate(["OnBoard-Users", "OnBoard-Admins", "OnBoard-Specialists"], CONFIG)
    assert result.status is AccessStatus.GRANTED
    assert result.roles == ("admin", "specialist")


def test_a_role_group_alone_does_not_grant_app_access() -> None:
    assert evaluate(["OnBoard-Admins"], CONFIG).status is AccessStatus.NO_APP_ACCESS


def test_unconfigured_access_groups_fail_closed() -> None:
    assert evaluate(["OnBoard-Users"], StaffAccessConfig()).status is AccessStatus.NO_APP_ACCESS


def test_bad_role_mapping_is_a_config_error(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("STAFF_ROLE_GROUPS", "OnBoard-Admins")
    with pytest.raises(ConfigError):
        load_staff_access_config()


@pytest.mark.parametrize(
    ("groups", "status", "roles"),
    [
        (["OnBoard-Users", "OnBoard-Admins"], "granted", ["admin"]),
        (["OnBoard-Users"], "role_pending", []),
        ([], "no_app_access", []),
    ],
)
def test_access_endpoint_reports_the_screen(
    groups: list[str], status: str, roles: list[str]
) -> None:
    body = client_with(groups).get("/api/access").json()
    assert body["status"] == status
    assert body["roles"] == roles
    assert body["name"] == "Staff Person"


def test_access_endpoint_needs_a_session() -> None:
    assert client_with(None).get("/api/access").status_code == 401


@pytest.mark.parametrize(
    ("groups", "code", "detail"),
    [
        (["OnBoard-Users", "OnBoard-Admins"], 200, None),
        (["OnBoard-Users", "OnBoard-Specialists"], 403, "role_not_permitted"),
        (["OnBoard-Users"], 403, "role_pending"),
        (["OnBoard-Admins"], 403, "no_app_access"),
    ],
)
def test_admin_settings_require_the_admin_role(
    groups: list[str], code: int, detail: str | None
) -> None:
    resp = client_with(groups).get("/api/admin/settings")
    assert resp.status_code == code
    if detail:
        assert resp.json()["detail"] == detail


def test_admin_settings_need_a_session() -> None:
    assert client_with(None).get("/api/admin/settings").status_code == 401


# --- login_hint ---------------------------------------------------------------


def test_login_forwards_a_valid_login_hint_to_okta() -> None:
    resp = client_with(None).get("/auth/login", params={"login_hint": "staff@mckesson.example"})
    query = parse_qs(urlparse(resp.headers["location"]).query)
    assert query["login_hint"] == ["staff@mckesson.example"]


@pytest.mark.parametrize("hint", ["not-an-email", "a@b", "x" * 300 + "@mckesson.example"])
def test_login_drops_an_invalid_login_hint(hint: str) -> None:
    resp = client_with(None).get("/auth/login", params={"login_hint": hint})
    assert "login_hint" not in parse_qs(urlparse(resp.headers["location"]).query)


# --- session timeout endpoints ------------------------------------------------


def test_session_status_does_not_count_as_activity(monkeypatch: pytest.MonkeyPatch) -> None:
    client = client_with(["OnBoard-Users"], session_idle_seconds=600, session_warning_seconds=120)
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
    client = client_with(["OnBoard-Users"], session_idle_seconds=600)
    start = time.time()
    monkeypatch.setattr("auth_core.session_login.deps.now", lambda: start + 300)
    assert client.post("/auth/session/extend").status_code == 403
    extended = client.post("/auth/session/extend", headers=ORIGIN).json()
    assert extended["idleExpiresIn"] >= 599


def test_session_status_after_idle_timeout_is_401(monkeypatch: pytest.MonkeyPatch) -> None:
    client = client_with(["OnBoard-Users"], session_idle_seconds=60)
    start = time.time()
    monkeypatch.setattr("auth_core.session_login.deps.now", lambda: start + 61)
    assert client.get("/auth/session").status_code == 401


def test_session_status_is_401_once_a_non_refreshable_token_is_due(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # The session has no refresh token and its access token lasts 3600s; with
    # the default 60s refresh skew it ends at 3540s, even though the idle and
    # absolute timeouts have not passed.
    client = client_with(["OnBoard-Users"], session_idle_seconds=7200)
    start = time.time()
    monkeypatch.setattr("auth_core.session_login.deps.now", lambda: start + 100)
    assert client.get("/auth/session").status_code == 200
    monkeypatch.setattr("auth_core.session_login.deps.now", lambda: start + 3560)
    assert client.get("/auth/session").status_code == 401


# --- mock McKesson federation (local dev only) --------------------------------


def mock_client(monkeypatch: pytest.MonkeyPatch) -> TestClient:
    monkeypatch.setenv("SIGNIN_GATEWAY", "mock")
    monkeypatch.setenv("ENVIRONMENT", "local")
    monkeypatch.setenv("CUSTOMER_SIGNIN_URL", "http://localhost:5173/login")
    mock = settings(
        issuer="",
        client_id="",
        client_secret="",
        redirect_uri="",
        authorize_url="",
        token_url="",
        revoke_url="",
        jwks_url="",
        gateway="mock",
        login_failure_url="http://localhost:5173/login/error?who=staff",
    )
    return TestClient(create_app(settings=mock), follow_redirects=False)


def test_mock_federation_signs_in_a_known_staff_user(monkeypatch: pytest.MonkeyPatch) -> None:
    client = mock_client(monkeypatch)
    resp = client.get("/auth/login", params={"login_hint": "admin@mckesson.example"})
    assert resp.status_code == 302
    assert resp.headers["location"] == f"{WEB_ORIGIN}/"
    assert "httponly" in resp.headers["set-cookie"].lower()
    assert client.get("/api/access").json()["status"] == "granted"


def test_mock_federation_sends_unknown_staff_to_the_failure_screen(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    resp = mock_client(monkeypatch).get(
        "/auth/login", params={"login_hint": "nobody@mckesson.example"}
    )
    assert re.fullmatch(
        r"http://localhost:5173/login/error\?who=staff&ref=MCK-AUTH-\d{5}", resp.headers["location"]
    )


def test_mock_federation_logs_the_login_without_the_email(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level("INFO")
    mock_client(monkeypatch).get("/auth/login", params={"login_hint": "admin@mckesson.example"})
    assert "staff_login" in caplog.text
    assert "staff-admin" in caplog.text  # the identity id
    assert "admin@mckesson.example" not in caplog.text


def test_mock_federation_logs_the_failure_reference_without_the_email(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level("INFO")
    resp = mock_client(monkeypatch).get(
        "/auth/login", params={"login_hint": "nobody@mckesson.example"}
    )
    reference = resp.headers["location"].rsplit("ref=", 1)[1]
    assert "login_failed" in caplog.text
    assert reference in caplog.text
    assert "nobody@mckesson.example" not in caplog.text


def test_mock_federation_without_a_hint_goes_to_the_shared_email_screen(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    resp = mock_client(monkeypatch).get("/auth/login")
    assert resp.headers["location"] == "http://localhost:5173/login"


def test_mock_staff_cover_every_access_screen() -> None:
    staff = load_mock_staff(local_fixture=None)
    statuses = {email: evaluate(u["groups"], CONFIG).status for email, u in staff.items()}
    assert set(statuses.values()) == {
        AccessStatus.GRANTED,
        AccessStatus.ROLE_PENDING,
        AccessStatus.NO_APP_ACCESS,
    }


def test_idp_error_text_is_not_logged_verbatim(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level("DEBUG")
    resp = client_with(None).get(
        "/auth/callback", params={"error": "<script>forged log line</script>", "state": "x"}
    )
    assert resp.status_code == 302
    assert "forged log line" not in caplog.text
    assert "other" in caplog.text


def test_known_idp_errors_are_logged(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level("DEBUG")
    client_with(None).get("/auth/callback", params={"error": "access_denied"})
    assert "access_denied" in caplog.text
