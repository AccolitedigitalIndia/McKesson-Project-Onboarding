"""Okta event hook receiver: secret check, verification challenge, event batch."""

from __future__ import annotations

from typing import Any

import pytest
from app.main import app
from fastapi.testclient import TestClient

SECRET = "hook-secret-for-tests"
URL = "/webhooks/okta/events"


@pytest.fixture(autouse=True)
def _hook_secret(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("OKTA_EVENT_HOOK_SECRET", SECRET)


def _batch(*events: dict[str, Any]) -> dict[str, Any]:
    return {"eventType": "com.okta.event_hook", "data": {"events": list(events)}}


PASSWORD_EVENT = {
    "eventType": "user.account.update_password",
    "uuid": "evt-1",
    "outcome": {"result": "SUCCESS"},
    "actor": {"id": "00u1", "alternateId": "person@example.com"},
    "target": [{"id": "00uTARGET", "type": "User", "alternateId": "person@example.com"}],
}


def test_verification_echoes_the_challenge() -> None:
    with TestClient(app) as client:
        response = client.get(
            URL,
            headers={"Authorization": SECRET, "x-okta-verification-challenge": "abc123"},
        )
    assert response.status_code == 200
    assert response.json() == {"verification": "abc123"}


def test_verification_without_a_challenge_is_400() -> None:
    with TestClient(app) as client:
        assert client.get(URL, headers={"Authorization": SECRET}).status_code == 400


def test_custom_header_secret_is_accepted() -> None:
    with TestClient(app) as client:
        response = client.get(
            URL, headers={"X-Okta-Hook-Secret": SECRET, "x-okta-verification-challenge": "c"}
        )
    assert response.status_code == 200


@pytest.mark.parametrize("headers", [{}, {"Authorization": "wrong"}, {"X-Okta-Hook-Secret": "x"}])
def test_a_wrong_or_missing_secret_is_401_and_nothing_is_processed(
    headers: dict[str, str],
) -> None:
    with TestClient(app) as client:
        assert client.post(URL, json=_batch(PASSWORD_EVENT), headers=headers).status_code == 401
        assert (
            client.get(URL, headers={**headers, "x-okta-verification-challenge": "c"}).status_code
            == 401
        )


def test_without_a_configured_secret_the_route_is_503(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("OKTA_EVENT_HOOK_SECRET")
    with TestClient(app) as client:
        response = client.post(URL, json=_batch(PASSWORD_EVENT), headers={"Authorization": ""})
    assert response.status_code == 503


@pytest.fixture
def activations(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """Replace the database flip; records the Okta ids it was asked to activate."""
    asked: list[str] = []

    async def fake(okta_user_id: str) -> bool:
        asked.append(okta_user_id)
        return okta_user_id == "00uTARGET"

    monkeypatch.setattr("app.data.onboard_users.activate_by_okta_user_id", fake)
    return asked


def test_events_are_acknowledged_and_counted(activations: list[str]) -> None:
    with TestClient(app) as client:
        response = client.post(
            URL,
            json=_batch(PASSWORD_EVENT, {"eventType": "user.session.start", "uuid": "evt-2"}),
            headers={"Authorization": SECRET},
        )
    assert response.status_code == 200
    assert response.json() == {"received": 2, "activated": 1}


def test_the_password_event_activates_the_user_with_that_okta_id(
    activations: list[str],
) -> None:
    with TestClient(app) as client:
        client.post(URL, json=_batch(PASSWORD_EVENT), headers={"Authorization": SECRET})
    assert activations == ["00uTARGET"]


def test_other_events_and_failed_outcomes_do_not_activate(activations: list[str]) -> None:
    failed = {**PASSWORD_EVENT, "outcome": {"result": "FAILURE"}}
    other = {**PASSWORD_EVENT, "eventType": "user.lifecycle.activate"}
    no_user = {**PASSWORD_EVENT, "target": []}
    with TestClient(app) as client:
        response = client.post(
            URL, json=_batch(failed, other, no_user), headers={"Authorization": SECRET}
        )
    assert response.json() == {"received": 3, "activated": 0}
    assert activations == []


def test_the_log_has_ids_and_outcome_but_no_email(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level("INFO")
    with TestClient(app) as client:
        client.post(URL, json=_batch(PASSWORD_EVENT), headers={"Authorization": SECRET})
    out = caplog.text
    assert "okta_event_received" in out
    assert "user.account.update_password" in out
    assert "00uTARGET" in out
    assert "person@example.com" not in out
    assert SECRET not in out


@pytest.mark.parametrize("body", [{}, {"data": {}}, {"data": {"events": "nope"}}, []])
def test_a_body_without_an_events_list_is_400(body: Any) -> None:
    with TestClient(app) as client:
        response = client.post(URL, json=body, headers={"Authorization": SECRET})
    assert response.status_code == 400


def test_invalid_json_is_400() -> None:
    with TestClient(app) as client:
        response = client.post(
            URL,
            content=b"not json",
            headers={"Authorization": SECRET, "Content-Type": "application/json"},
        )
    assert response.status_code == 400
