"""GET /users/inactive: the window comes from the caller or from configuration, never a built-in.

No database: the repository is replaced, so these check the route, its parameters and the guard.
"""

from __future__ import annotations

from typing import Any

import pytest
from fastapi.testclient import TestClient

from app.callers import BFF_INTERNAL, INVITATION_SERVICE
from app.deps import get_repository
from app.main import create_app
from testing.helpers import TEST_SERVICE_TOKENS, make_settings


class RecordingRepository:
    def __init__(self) -> None:
        self.days: list[int] = []

    async def list_inactive(self, *, days: int, **_: Any) -> tuple[list[Any], int]:
        self.days.append(days)
        return [], 0


def _client(repo: RecordingRepository, **settings: Any) -> TestClient:
    app = create_app(make_settings(**settings))
    app.dependency_overrides[get_repository] = lambda: repo
    return TestClient(app, headers={"x-service-token": TEST_SERVICE_TOKENS[BFF_INTERNAL]})


def test_without_days_and_without_a_configured_window_the_answer_is_422() -> None:
    repo = RecordingRepository()
    response = _client(repo).get("/users/inactive")

    assert response.status_code == 422
    assert response.json()["code"] == "days_required"
    assert "INACTIVE_USER_DAYS" in response.json()["message"]
    assert repo.days == []


def test_without_days_the_configured_window_is_used() -> None:
    repo = RecordingRepository()
    response = _client(repo, inactive_user_days=45).get("/users/inactive")

    assert response.status_code == 200
    assert response.json()["days"] == 45
    assert repo.days == [45]


def test_the_days_parameter_beats_the_configured_window() -> None:
    repo = RecordingRepository()
    response = _client(repo, inactive_user_days=45).get("/users/inactive", params={"days": 10})

    assert response.json()["days"] == 10
    assert repo.days == [10]


@pytest.mark.parametrize("days", [3651, 100_000, 10**12])
def test_there_is_no_upper_limit_on_days(days: int) -> None:
    repo = RecordingRepository()
    response = _client(repo).get("/users/inactive", params={"days": days})

    assert response.status_code == 200
    assert repo.days == [days]


@pytest.mark.parametrize("days", ["0", "-1", "abc"])
def test_days_must_be_a_whole_number_of_at_least_one(days: str) -> None:
    repo = RecordingRepository()
    assert _client(repo).get("/users/inactive", params={"days": days}).status_code == 422
    assert repo.days == []


def test_only_the_admin_service_may_call_it() -> None:
    app = create_app(make_settings())
    client = TestClient(app)
    other = {"x-service-token": TEST_SERVICE_TOKENS[INVITATION_SERVICE]}

    assert client.get("/users/inactive").status_code == 401
    assert client.get("/users/inactive", headers=other).status_code == 403


@pytest.mark.parametrize(
    ("method", "path"),
    [
        ("post", "/users/okta-status-events"),
        ("post", "/users/okta-status-events/evt-1/factors-reset"),
    ],
)
def test_only_bff_customer_may_send_okta_status_events(method: str, path: str) -> None:
    client = TestClient(create_app(make_settings()))
    other = {"x-service-token": TEST_SERVICE_TOKENS[INVITATION_SERVICE]}
    admin = {"x-service-token": TEST_SERVICE_TOKENS[BFF_INTERNAL]}

    assert getattr(client, method)(path).status_code == 401
    assert getattr(client, method)(path, headers=other).status_code == 403
    assert getattr(client, method)(path, headers=admin).status_code == 403
