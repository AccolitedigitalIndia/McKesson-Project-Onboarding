# Author: Mehzabeen Malik
"""The local mock staff sign-in's people (app.mock.users): one per My Queue dashboard role."""

from __future__ import annotations

import pytest
from app.main import create_app
from app.mock import users as mock_staff
from app.routes.queue import VIEW_QUEUE
from fastapi.testclient import TestClient
from mckesson_db.permission_matrix import ROLES
from shared_api import QUEUE_STAFF_ROLES
from testing.support import settings


@pytest.fixture
def mock_on(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ENVIRONMENT", "local")
    monkeypatch.setenv("SIGNIN_GATEWAY", "mock")


def test_every_mock_role_is_a_role_of_the_permission_matrix() -> None:
    held = {role for p in mock_staff.STAFF for role in p.get("roles", ())}
    assert held <= set(ROLES)


def test_every_dashboard_role_has_a_person_who_holds_only_that_role() -> None:
    alone = {p["roles"][0] for p in mock_staff.STAFF if len(p.get("roles", ())) == 1}
    assert {r.value for r in QUEUE_STAFF_ROLES} <= alone


@pytest.mark.usefixtures("mock_on")
def test_each_dashboard_person_may_open_their_queue() -> None:
    for p in mock_staff.STAFF:
        roles = set(p.get("roles", ())) & {r.value for r in QUEUE_STAFF_ROLES}
        if not roles:
            continue
        person = mock_staff.by_email(p["email"])
        assert person is not None
        assert VIEW_QUEUE in mock_staff.permission_codes(person)


@pytest.mark.usefixtures("mock_on")
def test_one_person_holds_two_dashboard_roles() -> None:
    person = mock_staff.by_email("lead.and.specialist@mckesson.example")
    assert person is not None
    assert set(person.roles) == {"onboarding.team_lead", "onboarding.specialist"}


def test_the_mock_person_with_no_role_gets_the_failure_screen_and_no_session(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The same plain refusal as the real sign-in: a reference, no cookie, no pending page."""
    monkeypatch.setenv("ENVIRONMENT", "local")
    monkeypatch.setenv("SIGNIN_GATEWAY", "mock")
    monkeypatch.setenv("SESSION_BACKEND", "memory")
    client = TestClient(create_app(settings=settings()), follow_redirects=False)

    response = client.get("/auth/login", params={"login_hint": "pending.role@mckesson.example"})

    assert response.status_code == 302
    assert "ref=MCK-AUTH-R01-" in response.headers["location"]  # R01: no role
    assert "role-pending" not in response.headers["location"]
    assert "set-cookie" not in response.headers


def test_nobody_is_found_outside_local(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SIGNIN_GATEWAY", "mock")
    monkeypatch.setenv("ENVIRONMENT", "dev")
    assert mock_staff.by_email("onboarding.lead@mckesson.example") is None
