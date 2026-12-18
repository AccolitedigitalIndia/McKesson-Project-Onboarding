"""A recorded invitation bounce is passed to the workflow runner (AC6), which finds the cases."""

from __future__ import annotations

import json
from typing import Any

import httpx
import pytest

from .test_okta_events import (
    BOUNCED_ADDRESS,
    SECRET,
    USER_SERVICE_TOKEN,
    _email_delivery,
    _post,
    _RealAsyncClient,
)

RUNNER_TOKEN = "runner-event-source-key-for-tests"
USER_UID = "0d5d2b0e-6f6e-4a3a-9a53-1c2f4f0f9a11"


@pytest.fixture(autouse=True)
def _hook_secret(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("OKTA_EVENT_HOOK_SECRET", SECRET)


@pytest.fixture
def services(monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    """Script the user-service and the runner: ``user`` and ``runner`` are handlers, ``calls`` the
    requests by host, ``clients`` the keyword arguments each client was built with."""
    from app import email_bounces, workflow_runner

    monkeypatch.setenv("USER_SERVICE_TOKEN", USER_SERVICE_TOKEN)
    monkeypatch.setenv("USER_SERVICE_URL", "http://user-service.test")
    monkeypatch.setenv("WORKFLOW_RUNNER_URL", "http://runner.test")
    monkeypatch.setenv("WORKFLOW_RUNNER_TOKEN", RUNNER_TOKEN)
    state: dict[str, Any] = {
        "calls": {"user-service.test": [], "runner.test": []},
        "clients": [],
        "user": lambda _: httpx.Response(200, json={"uid": USER_UID}),
        "runner": lambda _: httpx.Response(200, json={"case_uids": ["c-1", "c-2"]}),
    }

    def handle(request: httpx.Request) -> httpx.Response:
        host = request.url.host
        state["calls"][host].append(request)
        response: httpx.Response = state["user" if host == "user-service.test" else "runner"](
            request
        )
        return response

    def build(**kw: Any) -> httpx.AsyncClient:
        state["clients"].append(kw)
        return _RealAsyncClient(transport=httpx.MockTransport(handle), **kw)

    monkeypatch.setattr(email_bounces.httpx, "AsyncClient", build)
    monkeypatch.setattr(workflow_runner.httpx, "AsyncClient", build)
    return state


def test_the_bounce_is_passed_to_the_runner_after_it_is_recorded(
    services: dict[str, Any], caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level("INFO")
    assert _post(_email_delivery("FAILURE", "bounce")).status_code == 200

    [call] = services["calls"]["runner.test"]
    assert call.method == "POST"
    assert str(call.url) == "http://runner.test/invitation-bounces"
    assert call.headers["X-Service-Token"] == RUNNER_TOKEN
    assert json.loads(call.content) == {
        "user_uid": USER_UID,
        "okta_event_id": "evt-bounce-1",
        "occurred_at": "2026-11-30T14:26:04+00:00",
    }
    assert "bounce_forwarded" in caplog.text
    assert "matched" in caplog.text
    assert BOUNCED_ADDRESS not in caplog.text
    assert RUNNER_TOKEN not in caplog.text


def test_nothing_is_passed_when_no_invited_user_matches(services: dict[str, Any]) -> None:
    services["user"] = lambda _: httpx.Response(404, json={"code": "no_invitation"})
    assert _post(_email_delivery("FAILURE", "bounce")).status_code == 200
    assert services["calls"]["runner.test"] == []


def test_without_a_runner_token_it_logs_and_does_not_call(
    services: dict[str, Any],
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    monkeypatch.delenv("WORKFLOW_RUNNER_TOKEN")
    assert _post(_email_delivery("FAILURE", "bounce")).status_code == 200
    assert services["calls"]["runner.test"] == []
    assert "bounce_not_forwarded" in caplog.text
    assert "not_configured" in caplog.text


def test_a_user_service_answer_without_a_uid_is_not_passed(
    services: dict[str, Any], caplog: pytest.LogCaptureFixture
) -> None:
    services["user"] = lambda _: httpx.Response(200, json={"other": 1})
    assert _post(_email_delivery("FAILURE", "bounce")).status_code == 200
    assert services["calls"]["runner.test"] == []
    assert "no_user_uid" in caplog.text


def test_a_runner_error_is_logged_and_okta_still_gets_200(
    services: dict[str, Any], caplog: pytest.LogCaptureFixture
) -> None:
    services["runner"] = lambda _: httpx.Response(500)
    assert _post(_email_delivery("FAILURE", "bounce")).status_code == 200
    assert "bounce_not_forwarded" in caplog.text
    assert "bad_status" in caplog.text
    assert BOUNCED_ADDRESS not in caplog.text


def test_an_unreachable_runner_is_logged_and_okta_still_gets_200(
    services: dict[str, Any], caplog: pytest.LogCaptureFixture
) -> None:
    def refuse(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused", request=request)

    services["runner"] = refuse
    assert _post(_email_delivery("FAILURE", "bounce")).status_code == 200
    assert "bounce_not_forwarded" in caplog.text
    assert "unreachable" in caplog.text


def test_a_malformed_runner_url_is_logged_once_and_okta_still_gets_200(
    services: dict[str, Any],
    slept: list[float],
    caplog: pytest.LogCaptureFixture,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """``httpx.InvalidURL`` is not an ``httpx.HTTPError``: it used to escape the background task."""
    monkeypatch.setenv("WORKFLOW_RUNNER_URL", "http://runner.test:not-a-port")
    assert _post(_email_delivery("FAILURE", "bounce")).status_code == 200
    assert "bounce_not_forwarded" in caplog.text
    assert "bad_url" in caplog.text and "InvalidURL" in caplog.text
    assert "evt-bounce-1" in caplog.text
    assert slept == []  # trying again cannot fix a URL
    assert services["calls"]["runner.test"] == []
    assert "Traceback" not in caplog.text and "Task exception" not in caplog.text


def test_the_runner_call_has_a_timeout(services: dict[str, Any]) -> None:
    assert _post(_email_delivery("FAILURE", "bounce")).status_code == 200
    runner_client = services["clients"][-1]
    assert isinstance(runner_client["timeout"], httpx.Timeout)
    assert runner_client["timeout"].connect == 2.0


@pytest.fixture
def slept(monkeypatch: pytest.MonkeyPatch) -> list[float]:
    """No real waiting between tries: the delays are recorded."""
    from app import workflow_runner

    delays: list[float] = []

    async def record(seconds: float) -> None:
        delays.append(seconds)

    monkeypatch.setattr(workflow_runner.asyncio, "sleep", record)
    return delays


def test_a_runner_that_is_down_for_a_moment_gets_the_bounce_on_a_later_try(
    services: dict[str, Any], slept: list[float], caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level("INFO")
    answers = iter([httpx.Response(503), httpx.Response(502), httpx.Response(200, json={})])
    services["runner"] = lambda _: next(answers)
    assert _post(_email_delivery("FAILURE", "bounce")).status_code == 200
    assert len(services["calls"]["runner.test"]) == 3
    assert slept == [0.5, 1.0]
    assert "bounce_forwarded" in caplog.text
    assert "bounce_not_forwarded" not in caplog.text


def test_a_connection_error_is_tried_again(
    services: dict[str, Any], slept: list[float], caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level("INFO")
    calls = {"n": 0}

    def flaky(request: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        if calls["n"] == 1:
            raise httpx.ConnectError("refused", request=request)
        return httpx.Response(200, json={"case_uids": []})

    services["runner"] = flaky
    assert _post(_email_delivery("FAILURE", "bounce")).status_code == 200
    assert calls["n"] == 2
    assert "bounce_forwarded" in caplog.text


def test_it_gives_up_after_four_tries_and_logs_the_event_id(
    services: dict[str, Any], slept: list[float], caplog: pytest.LogCaptureFixture
) -> None:
    services["runner"] = lambda _: httpx.Response(503)
    assert _post(_email_delivery("FAILURE", "bounce")).status_code == 200
    assert len(services["calls"]["runner.test"]) == 4
    assert slept == [0.5, 1.0, 2.0]
    [line] = [r for r in caplog.records if "bounce_not_forwarded" in r.getMessage()]
    assert "evt-bounce-1" in caplog.text
    assert "attempts" in caplog.text


def test_a_refusal_by_the_runner_is_not_tried_again(
    services: dict[str, Any], slept: list[float], caplog: pytest.LogCaptureFixture
) -> None:
    services["runner"] = lambda _: httpx.Response(403)
    assert _post(_email_delivery("FAILURE", "bounce")).status_code == 200
    assert len(services["calls"]["runner.test"]) == 1
    assert slept == []
    assert "bad_status" in caplog.text


def test_a_bounce_without_a_time_is_not_passed(
    services: dict[str, Any], caplog: pytest.LogCaptureFixture
) -> None:
    import asyncio

    from app import workflow_runner

    asyncio.run(workflow_runner.forward_invitation_bounce(USER_UID, "evt-1", None))
    assert services["calls"]["runner.test"] == []
    assert "no_occurred_at" in caplog.text


@pytest.mark.parametrize("environment", ["dev", "qa"])
def test_dev_and_qa_refuse_to_start_without_the_runner_settings(
    monkeypatch: pytest.MonkeyPatch, environment: str
) -> None:
    """Where the runner runs, a bounce that cannot be passed on is a reason to stop."""
    from app.boot_checks import assert_bounce_forwarding_configured

    monkeypatch.setenv("ENVIRONMENT", environment)
    monkeypatch.setenv("WORKFLOW_RUNNER_URL", "http://runner.test")
    monkeypatch.setenv("WORKFLOW_RUNNER_TOKEN", RUNNER_TOKEN)
    assert assert_bounce_forwarding_configured() == []

    monkeypatch.delenv("WORKFLOW_RUNNER_TOKEN")
    with pytest.raises(RuntimeError, match="WORKFLOW_RUNNER_TOKEN"):
        assert_bounce_forwarding_configured()

    monkeypatch.setenv("WORKFLOW_RUNNER_TOKEN", RUNNER_TOKEN)
    monkeypatch.setenv("WORKFLOW_RUNNER_URL", "  ")
    with pytest.raises(RuntimeError, match="WORKFLOW_RUNNER_URL"):
        assert_bounce_forwarding_configured()


@pytest.mark.parametrize("environment", ["production", "prod", "stage", ""])
def test_production_starts_without_the_runner_settings_and_says_so(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture, environment: str
) -> None:
    """No runner runs in production yet: the customer sign-in must not stop for a bounce. An
    unset ENVIRONMENT counts as production."""
    from app.boot_checks import assert_bounce_forwarding_configured

    monkeypatch.setenv("ENVIRONMENT", environment)
    monkeypatch.delenv("WORKFLOW_RUNNER_URL", raising=False)
    monkeypatch.delenv("WORKFLOW_RUNNER_TOKEN", raising=False)

    missing = assert_bounce_forwarding_configured()

    assert missing == ["WORKFLOW_RUNNER_URL", "WORKFLOW_RUNNER_TOKEN"]
    assert "bounce_forwarding_not_configured" in caplog.text


def test_production_with_the_runner_settings_says_nothing(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    from app.boot_checks import assert_bounce_forwarding_configured

    monkeypatch.setenv("ENVIRONMENT", "production")
    monkeypatch.setenv("WORKFLOW_RUNNER_URL", "http://runner.test")
    monkeypatch.setenv("WORKFLOW_RUNNER_TOKEN", RUNNER_TOKEN)

    assert assert_bounce_forwarding_configured() == []
    assert "bounce_forwarding_not_configured" not in caplog.text


def test_local_starts_without_the_runner_settings(monkeypatch: pytest.MonkeyPatch) -> None:
    from app.boot_checks import assert_bounce_forwarding_configured

    monkeypatch.setenv("ENVIRONMENT", "local")
    monkeypatch.delenv("WORKFLOW_RUNNER_TOKEN", raising=False)
    monkeypatch.delenv("WORKFLOW_RUNNER_URL", raising=False)
    assert_bounce_forwarding_configured()


def test_create_app_refuses_in_dev_without_the_runner_settings(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.main import create_app

    monkeypatch.setenv("ENVIRONMENT", "dev")
    monkeypatch.setenv("DATABASE_URL", "postgresql+asyncpg://u:p@127.0.0.1:1/none")
    monkeypatch.delenv("WORKFLOW_RUNNER_TOKEN", raising=False)
    with pytest.raises(RuntimeError, match="WORKFLOW_RUNNER"):
        create_app()
