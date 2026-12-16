"""Okta event hook receiver: secret check, verification challenge, event batch."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from typing import Any

import httpx
import pytest
from app.data import onboard_users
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


def test_events_are_acknowledged_and_counted() -> None:
    with TestClient(app) as client:
        response = client.post(
            URL,
            json=_batch(PASSWORD_EVENT, {"eventType": "user.session.start", "uuid": "evt-2"}),
            headers={"Authorization": SECRET},
        )
    assert response.status_code == 200
    assert response.json() == {"received": 2}


def test_a_password_event_without_the_services_is_acknowledged_and_changes_nothing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """`update_password` runs through the lifecycle processor, which needs the invitation-service
    (Okta's real status) and the user-service. With neither configured it is skipped (logged as an
    ERROR) and the hook still answers 200; the behaviour with them is in
    test_okta_lifecycle_events.py.
    """
    for name in ("INVITATION_SERVICE_URL", "INVITATION_SERVICE_API_KEY", "USER_SERVICE_TOKEN"):
        monkeypatch.delenv(name, raising=False)
    assert not hasattr(onboard_users, "activate_by_okta_user_id")
    with TestClient(app) as client:
        response = client.post(URL, json=_batch(PASSWORD_EVENT), headers={"Authorization": SECRET})
    assert response.status_code == 200
    assert response.json() == {"received": 1}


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


BOUNCED_ADDRESS = "bounced-invitee@example.com"


def _email_delivery(
    result: str, reason: str | None, *, target: list[dict[str, Any]] | None = None
) -> dict[str, Any]:
    """A `system.email.delivery` event shaped like the bounce seen in the dev Okta org."""
    return {
        "eventType": "system.email.delivery",
        "uuid": "evt-bounce-1",
        "published": "2026-11-30T14:26:04.000Z",
        "actor": {"id": "0oa-system", "type": "SystemPrincipal", "displayName": "Okta System"},
        "outcome": {"result": result, "reason": reason},
        "target": (
            target
            if target is not None
            else [{"id": BOUNCED_ADDRESS, "type": "email", "alternateId": BOUNCED_ADDRESS}]
        ),
    }


@pytest.fixture
def handled(monkeypatch: pytest.MonkeyPatch) -> list[Any]:
    """The bounces the route hands to `handle_email_bounce`."""
    from app.email_bounces import handle_email_bounce
    from app.routes import okta_events

    # The real handler runs too: without a token it only logs, and never calls the network.
    monkeypatch.delenv("USER_SERVICE_TOKEN", raising=False)
    seen: list[Any] = []

    async def record(bounce: Any) -> None:
        seen.append(bounce)
        await handle_email_bounce(bounce)

    monkeypatch.setattr(okta_events, "handle_email_bounce", record)
    return seen


def _post(*events: dict[str, Any]) -> Any:
    with TestClient(app) as client:
        return client.post(URL, json=_batch(*events), headers={"Authorization": SECRET})


def test_a_bounce_is_handed_to_the_bounce_handler(handled: list[Any]) -> None:
    response = _post(_email_delivery("FAILURE", "bounce"))
    assert response.status_code == 200
    assert response.json() == {"received": 1}
    assert len(handled) == 1
    bounce = handled[0]
    assert bounce.email == BOUNCED_ADDRESS
    assert bounce.okta_event_id == "evt-bounce-1"
    assert bounce.occurred_at == datetime(2026, 11, 30, 14, 26, 4, tzinfo=UTC)


@pytest.mark.parametrize("published", ["yesterday", "2026-11-30T14:26:04", 12345, None])
def test_a_bad_or_naive_published_time_is_dropped_not_fatal(
    handled: list[Any], published: Any
) -> None:
    _post({**_email_delivery("FAILURE", "bounce"), "published": published})
    assert len(handled) == 1
    assert handled[0].occurred_at is None  # the user-service uses the time of the call


def test_an_unknown_failure_reason_is_logged_as_other(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level("INFO")
    _post(_email_delivery("FAILURE", "550 mailbox unavailable for x@example.com"))
    assert "email_delivery_failure_ignored" in caplog.text
    assert "'reason': 'other'" in caplog.text
    assert "x@example.com" not in caplog.text


def test_the_bounce_reason_and_target_type_are_matched_case_insensitively(
    handled: list[Any],
) -> None:
    target = [{"id": BOUNCED_ADDRESS, "type": "EMAIL"}]
    _post(_email_delivery("FAILURE", "Bounce", target=target))
    assert len(handled) == 1


@pytest.mark.parametrize(
    ("result", "reason"),
    [("SUCCESS", None), ("SUCCESS", "delivered"), ("FAILURE", "deferred"), ("FAILURE", "dropped")],
)
def test_other_delivery_outcomes_are_not_bounces(
    handled: list[Any], result: str, reason: str | None
) -> None:
    response = _post(_email_delivery(result, reason))
    assert response.json() == {"received": 1}
    assert handled == []


@pytest.mark.parametrize(
    "target",
    [[], [{"id": "00uUSER", "type": "User"}], [{"id": "not-an-address", "type": "email"}]],
)
def test_a_bounce_without_an_email_target_is_logged_and_skipped(
    handled: list[Any], target: list[dict[str, Any]], caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level("INFO")
    response = _post(_email_delivery("FAILURE", "bounce", target=target))
    assert response.status_code == 200
    assert handled == []
    assert "email_bounce_target_missing" in caplog.text


def test_a_bounce_that_is_not_an_email_delivery_event_is_ignored(handled: list[Any]) -> None:
    event = {**_email_delivery("FAILURE", "bounce"), "eventType": "user.session.start"}
    _post(event)
    assert handled == []


def test_a_bounce_with_a_bad_secret_is_not_handled(handled: list[Any]) -> None:
    with TestClient(app) as client:
        response = client.post(
            URL, json=_batch(_email_delivery("FAILURE", "bounce")), headers={"Authorization": "x"}
        )
    assert response.status_code == 401
    assert handled == []


def test_the_bounce_log_has_the_event_id_but_not_the_address(
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level("INFO")
    _post(_email_delivery("FAILURE", "bounce"))
    out = caplog.text
    assert "email_bounce_received" in out
    assert "evt-bounce-1" in out
    assert BOUNCED_ADDRESS not in out


def test_the_bounce_repr_hides_the_address(handled: list[Any]) -> None:
    _post(_email_delivery("FAILURE", "bounce"))
    assert BOUNCED_ADDRESS not in repr(handled[0])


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


# --- Recording the bounce through the user-service -------------------------------------------

_RealAsyncClient = httpx.AsyncClient
USER_SERVICE_TOKEN = "user-service-token-for-tests"


@pytest.fixture
def user_service(monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    """Script the user-service: set ["handler"]; requests are recorded in ["calls"]."""
    from app import email_bounces

    monkeypatch.setenv("USER_SERVICE_TOKEN", USER_SERVICE_TOKEN)
    monkeypatch.setenv("USER_SERVICE_URL", "http://user-service.test")
    # These tests are about the user-service call: the runner call has its own file
    # (test_workflow_runner_call.py), so here it is not configured and is skipped.
    monkeypatch.delenv("WORKFLOW_RUNNER_TOKEN", raising=False)
    state: dict[str, Any] = {
        "calls": [],
        "handler": lambda _: httpx.Response(200, json={"uid": "u-123"}),
    }

    def handle(request: httpx.Request) -> httpx.Response:
        state["calls"].append(request)
        response: httpx.Response = state["handler"](request)
        return response

    monkeypatch.setattr(
        email_bounces.httpx,
        "AsyncClient",
        lambda **kw: _RealAsyncClient(transport=httpx.MockTransport(handle), **kw),
    )
    return state


def test_a_bounce_is_recorded_through_the_user_service(
    user_service: dict[str, Any], caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level("INFO")
    response = _post(_email_delivery("FAILURE", "bounce"))

    assert response.status_code == 200
    [call] = user_service["calls"]
    assert call.method == "POST"
    assert str(call.url) == "http://user-service.test/users/invitation-bounces"
    assert call.headers["X-Service-Token"] == USER_SERVICE_TOKEN
    assert json.loads(call.content) == {
        "email": BOUNCED_ADDRESS,
        "okta_event_id": "evt-bounce-1",
        "occurred_at": "2026-11-30T14:26:04+00:00",
    }
    assert "invitation_bounced" in caplog.text
    assert "u-123" in caplog.text
    assert BOUNCED_ADDRESS not in caplog.text
    assert USER_SERVICE_TOKEN not in caplog.text


def test_a_bounce_with_no_pending_invitation_is_logged_as_unmatched(
    user_service: dict[str, Any], caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level("INFO")
    user_service["handler"] = lambda _: httpx.Response(404, json={"code": "no_invitation"})
    response = _post(_email_delivery("FAILURE", "bounce"))
    assert response.status_code == 200
    assert "email_bounce_unmatched" in caplog.text
    assert "email_bounce_not_recorded" not in caplog.text


def test_a_user_service_error_is_logged_and_okta_still_gets_200(
    user_service: dict[str, Any], caplog: pytest.LogCaptureFixture
) -> None:
    user_service["handler"] = lambda _: httpx.Response(500)
    response = _post(_email_delivery("FAILURE", "bounce"))
    assert response.status_code == 200
    assert "email_bounce_not_recorded" in caplog.text
    assert "bad_status" in caplog.text


def test_an_unreachable_user_service_is_logged_and_okta_still_gets_200(
    user_service: dict[str, Any], caplog: pytest.LogCaptureFixture
) -> None:
    def fail(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused", request=request)

    user_service["handler"] = fail
    response = _post(_email_delivery("FAILURE", "bounce"))
    assert response.status_code == 200
    assert "email_bounce_not_recorded" in caplog.text
    assert "unreachable" in caplog.text


def test_without_a_user_service_token_the_bounce_is_only_logged(
    user_service: dict[str, Any], monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    monkeypatch.delenv("USER_SERVICE_TOKEN")
    response = _post(_email_delivery("FAILURE", "bounce"))
    assert response.status_code == 200
    assert user_service["calls"] == []
    assert "email_bounce_not_recorded" in caplog.text
    assert "not_configured" in caplog.text


def test_a_non_bounce_never_calls_the_user_service(user_service: dict[str, Any]) -> None:
    _post(_email_delivery("FAILURE", "deferred"), _email_delivery("SUCCESS", None))
    assert user_service["calls"] == []
