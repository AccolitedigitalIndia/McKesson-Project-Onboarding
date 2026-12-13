"""The dev/QA-only password sign-in route in the customer BFF (ADR-0009).

The route does not exist unless PASSWORD_LOGIN is on and ENVIRONMENT is dev or qa; the flag in
any other environment stops the app from starting. Okta sign-in is untouched either way.
"""

from __future__ import annotations

import pytest
from app.main import create_app
from fastapi.routing import APIRoute
from session_login.password_login import PasswordLoginNotAllowed

PATH = "/auth/password/login"
PATHS = (PATH, "/auth/password/status", "/auth/password/set-password")


@pytest.fixture(autouse=True)
def _a_deployed_app_without_its_other_settings(monkeypatch: pytest.MonkeyPatch) -> None:
    """Builds the app as a deployed one without the database, key and service settings this test
    does not exercise: the in-process session backend stands in, and the Okta lifecycle check is
    skipped. What is under test is only the decision to mount (or refuse) the password route."""
    monkeypatch.setattr("app.main.build_session_backend", lambda *a, **k: None)
    monkeypatch.setattr("app.main.check_okta_lifecycle_configured", lambda: None)


def _paths() -> set[str]:
    return {r.path for r in create_app().routes if isinstance(r, APIRoute)}


def test_the_route_does_not_exist_without_the_flag(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ENVIRONMENT", "local")
    monkeypatch.delenv("PASSWORD_LOGIN", raising=False)
    assert not set(PATHS) & _paths()


@pytest.mark.parametrize("environment", ["prod", "stage", "local", ""])
def test_the_flag_outside_dev_and_qa_stops_the_app(
    monkeypatch: pytest.MonkeyPatch, environment: str
) -> None:
    monkeypatch.setenv("ENVIRONMENT", environment)
    monkeypatch.setenv("PASSWORD_LOGIN", "true")
    monkeypatch.setenv("DATABASE_URL", "postgresql://u:p@127.0.0.1:1/x_test")
    with pytest.raises(PasswordLoginNotAllowed):
        create_app()


@pytest.mark.parametrize("environment", ["dev", "qa"])
def test_the_route_exists_and_is_declared_public_in_dev_and_qa(
    monkeypatch: pytest.MonkeyPatch, environment: str
) -> None:
    monkeypatch.setenv("ENVIRONMENT", environment)
    monkeypatch.setenv("PASSWORD_LOGIN", "true")
    monkeypatch.setenv("DATABASE_URL", "postgresql://u:p@127.0.0.1:1/x_test")
    # create_app() also runs assert_routes_declared: an undeclared route would stop it here.
    assert set(PATHS) <= _paths()
