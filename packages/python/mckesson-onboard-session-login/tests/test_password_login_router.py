"""POST /auth/password/login: what the browser sees (a fake backend; the database is in itests/)."""

from __future__ import annotations

import re
from collections.abc import Iterator

import pytest
from auth_core.session_login import REFUSED_NO_ROLE, LoginRefused, install_session_login
from auth_core.session_login.settings import Settings
from fastapi import FastAPI
from fastapi.testclient import TestClient

from session_login.backend import SessionCoreBackend
from session_login.password_login import CredentialStatus
from session_login.password_login_router import password_login_router
from session_login.passwords import PasswordRefused

ORIGIN = "http://localhost"
GOOD = {"email": "a@example.com", "password": "correct horse battery"}


class _FakeBackend(SessionCoreBackend):
    """A SessionCoreBackend that answers without a database."""

    def __init__(self, outcome: str | Exception | CredentialStatus) -> None:
        self.outcome = outcome
        self.calls: list[tuple[str, str]] = []

    def cookie_max_age(self) -> int:
        return 600

    async def password_status(self, email: str, *, only_user_type: str) -> CredentialStatus:
        self.calls.append((only_user_type, email))
        assert isinstance(self.outcome, CredentialStatus)
        return self.outcome

    async def choose_password(self, email: str, *, only_user_type: str, **details: str) -> None:
        self.calls.append((only_user_type, email))
        self.details = details
        if isinstance(self.outcome, Exception):
            raise self.outcome

    async def login_with_password(self, email: str, password: str, *, only_user_type: str) -> str:
        self.calls.append((only_user_type, email))
        if isinstance(self.outcome, Exception):
            raise self.outcome
        assert isinstance(self.outcome, str)
        return self.outcome


def _settings() -> Settings:
    return Settings(
        issuer="https://idp.example/oauth2/default",
        client_id="c",
        client_secret="s",
        redirect_uri=f"{ORIGIN}/auth/callback",
        web_origin=ORIGIN,
        cookie_secure=False,
        session_idle_seconds=1800,
        session_absolute_seconds=28800,
        cookie_name="bff_test_session",
    )


@pytest.fixture(autouse=True)
def _dev(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    monkeypatch.setenv("PASSWORD_LOGIN", "true")
    monkeypatch.setenv("ENVIRONMENT", "dev")
    yield


def _client(backend: SessionCoreBackend, *, user_type: str = "external") -> TestClient:
    app = FastAPI()
    install_session_login(
        app,
        default_cookie_name="bff_test_session",
        required=False,
        settings=_settings(),
        backend=backend,
    )
    router = password_login_router(only_user_type=user_type)
    assert router is not None
    app.include_router(router)
    return TestClient(app)


def _post(client: TestClient, body: dict[str, str] | None = None, origin: str | None = ORIGIN):  # type: ignore[no-untyped-def]
    headers = {"origin": origin} if origin else {}
    return client.post("/auth/password/login", json=body or GOOD, headers=headers)


def test_success_is_a_204_with_the_session_cookie() -> None:
    backend = _FakeBackend("the-secret")
    response = _post(_client(backend))
    assert response.status_code == 204
    cookie = response.headers["set-cookie"]
    assert "bff_test_session=the-secret" in cookie
    assert "HttpOnly" in cookie and "samesite=lax" in cookie.lower()
    assert backend.calls == [("external", "a@example.com")]


def test_each_bff_passes_only_its_own_user_type() -> None:
    backend = _FakeBackend("s")
    _post(_client(backend, user_type="internal"))
    assert backend.calls[0][0] == "internal"


@pytest.mark.parametrize(
    "reason", ["no_credential", "bad_password", "locked", "ambiguous", "not_active", "no_tenant"]
)
def test_every_refusal_is_the_same_401_with_a_reference(reason: str) -> None:
    response = _post(_client(_FakeBackend(LoginRefused(reason))))
    assert response.status_code == 401
    body = response.json()
    assert body["detail"] == "Invalid email or password"
    assert body["reference"].startswith("MCK-AUTH-")
    assert "-R01-" not in body["reference"]  # only a no-role refusal carries the tag
    assert reason not in response.text
    assert "set-cookie" not in response.headers


def test_a_customer_with_no_role_gets_the_same_401() -> None:
    response = _post(_client(_FakeBackend(LoginRefused(REFUSED_NO_ROLE))))
    assert response.status_code == 401


def test_staff_with_no_role_get_the_same_401_with_a_reference() -> None:
    # A plain refusal: the browser is not told why, only a reference support can look up.
    response = _post(_client(_FakeBackend(LoginRefused(REFUSED_NO_ROLE)), user_type="internal"))
    assert response.status_code == 401
    body = response.json()
    assert body["detail"] == "Invalid email or password"
    assert re.fullmatch(r"MCK-AUTH-R01-\d{5}", body["reference"])  # tagged like the Okta path
    assert "role" not in response.text.lower().replace("reference", "")
    assert "set-cookie" not in response.headers


def test_a_request_from_another_origin_is_refused_before_any_check() -> None:
    backend = _FakeBackend("s")
    response = _post(_client(backend), origin="https://evil.example")
    assert response.status_code == 403
    assert _post(_client(backend), origin=None).status_code == 403
    assert backend.calls == []


def test_a_bad_body_is_a_422_and_no_check_runs() -> None:
    backend = _FakeBackend("s")
    client = _client(backend)
    assert _post(client, {"email": "a@example.com"}).status_code == 422
    assert _post(client, {"email": "a@example.com", "password": "x" * 1025}).status_code == 422
    assert backend.calls == []


def test_the_in_process_backend_has_no_passwords() -> None:
    app = FastAPI()
    install_session_login(
        app, default_cookie_name="bff_test_session", required=False, settings=_settings()
    )
    router = password_login_router(only_user_type="external")
    assert router is not None
    app.include_router(router)
    assert _post(TestClient(app)).status_code == 404


SETUP = {
    "email": "a@example.com",
    "answer_1": "rex",
    "answer_2": "lisbon",
    "password": "correct horse battery",
}


def _setup(client: TestClient, body: dict[str, str] | None = None, origin: str | None = ORIGIN):  # type: ignore[no-untyped-def]
    headers = {"origin": origin} if origin else {}
    return client.post("/auth/password/set-password", json=body or SETUP, headers=headers)


def test_status_says_whether_a_password_is_set_and_gives_the_questions() -> None:
    questions = CredentialStatus(True, False, ("First pet?", "First city?"))
    response = _client(_FakeBackend(questions)).post(
        "/auth/password/status", json={"email": "a@example.com"}, headers={"origin": ORIGIN}
    )
    assert response.status_code == 200
    assert response.json() == {
        "exists": True,
        "password_set": False,
        "questions": ["First pet?", "First city?"],
    }
    done = _client(_FakeBackend(CredentialStatus(True, True, None))).post(
        "/auth/password/status", json={"email": "a@example.com"}, headers={"origin": ORIGIN}
    )
    assert done.json() == {"exists": True, "password_set": True, "questions": None}


def test_status_from_another_origin_is_refused() -> None:
    backend = _FakeBackend(CredentialStatus(True, True, None))
    response = _client(backend).post(
        "/auth/password/status", json={"email": "a@example.com"}, headers={"origin": "https://x.io"}
    )
    assert response.status_code == 403 and backend.calls == []


def test_set_password_success_is_a_204_and_no_cookie() -> None:
    backend = _FakeBackend("unused")
    response = _setup(_client(backend, user_type="internal"))
    assert response.status_code == 204
    assert "set-cookie" not in response.headers
    assert backend.calls == [("internal", "a@example.com")]
    assert "dob" not in backend.details  # the date of birth is no longer asked


@pytest.mark.parametrize("reason", ["no_credential", "bad_details", "locked", "already_set"])
def test_set_password_refusals_are_one_401_with_a_reference(reason: str) -> None:
    response = _setup(_client(_FakeBackend(LoginRefused(reason))))
    assert response.status_code == 401
    body = response.json()
    assert body["detail"] == "The details do not match"
    assert body["reference"].startswith("MCK-AUTH-")
    assert "-R01-" not in body["reference"]  # only a no-role refusal carries the tag
    assert reason not in response.text


def test_a_password_that_breaks_the_rules_is_a_422_with_the_rule() -> None:
    response = _setup(_client(_FakeBackend(PasswordRefused("the password must have at least 12"))))
    assert response.status_code == 422
    assert response.json()["detail"] == "password_rules"
    assert "at least 12" in response.json()["message"]


def test_set_password_from_another_origin_is_refused() -> None:
    backend = _FakeBackend("s")
    assert _setup(_client(backend), origin="https://evil.example").status_code == 403
    assert _setup(_client(backend), origin=None).status_code == 403
    assert backend.calls == []


@pytest.mark.parametrize("path", ["/auth/password/status", "/auth/password/set-password"])
def test_the_other_two_routes_also_refuse_another_origin(path: str) -> None:
    backend = _FakeBackend(CredentialStatus(True, False, ("q1?", "q2?")))
    client = _client(backend)
    body = {
        "email": "a@example.com",
        "answer_1": "x",
        "answer_2": "y",
        "password": "a long enough password",
    }
    for headers in ({"origin": "https://evil.example"}, {}):
        assert client.post(path, json=body, headers=headers).status_code == 403
    assert backend.calls == []


def test_no_email_or_password_reaches_the_log() -> None:
    from structlog.testing import capture_logs

    secret_body = {"email": "someone.private@example.com", "password": "hunter2-hunter2"}
    with capture_logs() as logs:
        _post(_client(_FakeBackend(LoginRefused("bad_password"))), secret_body)
        _post(_client(_FakeBackend("s")), secret_body)
    text = repr(logs)
    assert "someone.private" not in text and "hunter2" not in text
    assert any(entry["event"] == "password_login_failed" for entry in logs)
