"""The dev/QA-only password sign-in route in the staff BFF (ADR-0009).

The route does not exist unless PASSWORD_LOGIN is on and ENVIRONMENT is dev or qa; the flag in
any other environment stops the app from starting. Okta sign-in is untouched either way.
"""

from __future__ import annotations

import pytest
from app.main import create_app
from session_login.password_login import PasswordLoginNotAllowed

PATH = "/auth/password/login"
PATHS = (
    PATH,
    "/auth/password/status",
    "/auth/password/set-password",
    "/api/admin/password-users/import",  # the admin's CSV import: same switch, same two environments
)


@pytest.fixture(autouse=True)
def _a_deployed_app_without_its_other_settings(monkeypatch: pytest.MonkeyPatch) -> None:
    """The in-process session backend stands in for the database one: what is under test is only
    the decision to mount (or refuse) the password route."""
    monkeypatch.setattr("app.main.build_session_backend", lambda *a, **k: None)


def _paths() -> set[str]:
    # The OpenAPI document lists the routes of included routers whichever way FastAPI stores them.
    return set(create_app().openapi()["paths"])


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
    with pytest.raises(PasswordLoginNotAllowed):
        create_app()


@pytest.mark.parametrize("environment", ["dev", "qa"])
def test_the_route_exists_and_is_declared_public_in_dev_and_qa(
    monkeypatch: pytest.MonkeyPatch, environment: str
) -> None:
    monkeypatch.setenv("ENVIRONMENT", environment)
    monkeypatch.setenv("PASSWORD_LOGIN", "true")
    # create_app() also runs assert_routes_declared: an undeclared route would stop it here.
    assert set(PATHS) <= _paths()
