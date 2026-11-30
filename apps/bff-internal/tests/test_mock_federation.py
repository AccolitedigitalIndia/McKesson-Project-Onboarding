"""The mock McKesson federation (local development only; in-process sessions).

It proves WHO signed in and nothing else: what the person may do is read from the database, so a
mock staff member needs an existing, pre-provisioned internal row (the end-to-end part of that
is in test_authz_matrix.py)."""

from __future__ import annotations

import re

import pytest
from app.main import create_app
from app.mock_federation import load_mock_staff
from fastapi.testclient import TestClient

from tests.support import WEB_ORIGIN, settings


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
    # The sign-in is a session, not an authorization: this person has no row in this (database
    # free) test, so the portal refuses them. The provisioned case is in test_authz_matrix.py.
    assert client.get("/auth/session").status_code == 200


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


def test_mock_federation_is_refused_with_database_sessions(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A mock identity carries no verifiable Okta token, which a database session needs."""
    for name, value in {
        "SESSION_BACKEND": "db",
        "DATABASE_URL": "postgresql://u:p@localhost:5432/x",
        "SESSION_REFRESH_TOKEN_KEYS": "k",
        "SERVICE_TOKEN_PRIVATE_KEY_PEM": "pem",
        "SERVICE_TOKEN_KID": "k1",
        "SESSION_WARNING_SECONDS": "60",
        "SIGNIN_GATEWAY": "mock",
    }.items():
        monkeypatch.setenv(name, value)
    with pytest.raises(RuntimeError, match="does not support SIGNIN_GATEWAY=mock"):
        create_app(settings=settings(gateway="mock"))


def test_mock_staff_are_test_identities_with_no_groups() -> None:
    """The fixture names people only: roles come from the database, never from the file."""
    staff = load_mock_staff(local_fixture=None)
    assert staff and all("groups" not in u for u in staff.values())
    assert all(email.endswith("@mckesson.example") for email in staff)
