"""POST /auth/route: the shared sign-in page asks which login to start for an email."""

from __future__ import annotations

from collections.abc import Iterator

import pytest
from app.limiter import limiter
from app.main import app
from fastapi.testclient import TestClient

STAFF_APP = "http://localhost:5174"


@pytest.fixture(autouse=True)
def _env(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    monkeypatch.setenv("STAFF_EMAIL_DOMAINS", "mckesson.com")
    monkeypatch.setenv("STAFF_APP_URL", STAFF_APP + "/")
    limiter.reset()
    yield
    limiter.reset()


def _route(email: str) -> object:
    with TestClient(app) as client:
        return client.post("/auth/route", json={"email": email})


def test_staff_email_gets_the_staff_apps_login_url() -> None:
    r = _route("Someone@McKesson.com")  # type: ignore[attr-defined]
    assert r.status_code == 200  # type: ignore[attr-defined]
    assert r.json() == {"audience": "staff", "login_url": f"{STAFF_APP}/auth/login"}  # type: ignore[attr-defined]


def test_other_emails_get_the_same_origin_customer_login() -> None:
    r = _route("dr.patel@patelretina.example")  # type: ignore[attr-defined]
    assert r.status_code == 200  # type: ignore[attr-defined]
    assert r.json() == {"audience": "customer", "login_url": "/auth/login"}  # type: ignore[attr-defined]


def test_lookalike_domain_is_a_customer() -> None:
    r = _route("a@mckesson.com.evil.io")  # type: ignore[attr-defined]
    assert r.json()["audience"] == "customer"  # type: ignore[attr-defined]


def test_malformed_email_is_422() -> None:
    assert _route("not-an-email").status_code == 422  # type: ignore[attr-defined]


def test_staff_without_staff_app_url_is_503(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("STAFF_APP_URL")
    assert _route("a@mckesson.com").status_code == 503  # type: ignore[attr-defined]


def test_route_is_rate_limited() -> None:
    with TestClient(app) as client:
        codes = [
            client.post("/auth/route", json={"email": "a@x.example"}).status_code for _ in range(25)
        ]
    assert codes[:20] == [200] * 20
    assert 429 in codes[20:]
