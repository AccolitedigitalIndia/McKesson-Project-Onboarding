"""Okta lifecycle events through the event hook (MPL344-D1).

`user.lifecycle.activate / suspend / unsuspend / deactivate / delete.initiated` and
`user.account.update_password` are dispatched to the user-lifecycle processor, which hands each to
the user-service (`POST /users/okta-status-events`). For activate and the password change it first
reads Okta's real status (through the invitation-service) and sends it along. A failure answers 5xx
so Okta redelivers the batch (the user-service ignores an event it has already seen).
"""

from __future__ import annotations

import json
from typing import Any

import httpx
import pytest
from app.data import onboard_users
from app.main import app
from app.okta_events import factor_reset
from app.signin import recovery_state_client
from app.signin.gateway import GatewayError
from app.signin.recovery_state_client import RecoveryState
from fastapi.testclient import TestClient

SECRET = "hook-secret-for-tests"
URL = "/webhooks/okta/events"
TOKEN = "user-service-token-for-tests"
_RealAsyncClient = httpx.AsyncClient


def lifecycle(
    event_type: str,
    event_id: str = "evt-1",
    result: str = "SUCCESS",
    okta_user_id: str | None = "00uTARGET",
) -> dict[str, Any]:
    target = (
        [{"id": okta_user_id, "type": "User", "alternateId": "person@example.com"}]
        if okta_user_id
        else []
    )
    return {
        "eventType": event_type,
        "uuid": event_id,
        "published": "2026-12-07T14:30:00.000Z",
        "outcome": {"result": result},
        "actor": {"id": "00uADMIN", "alternateId": "admin@example.com"},
        "target": target,
    }


def user_service_answer(
    outcome: str = "applied",
    before: str = "invited",
    after: str = "active",
    duplicate: bool = False,
    factors_reset_at: str | None = None,
) -> httpx.Response:
    return httpx.Response(
        200,
        json={
            "outcome": outcome,
            "duplicate": duplicate,
            "status_before": before,
            "factors_reset_at": factors_reset_at,
            "user": {"uid": "11111111-1111-1111-1111-111111111111", "status": after},
        },
    )


@pytest.fixture
def env(monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    """The hook secret, a scripted user-service (set ["handler"]), a scripted Okta status read
    (set ["okta_status"]: a status, None for no such user, or an exception to raise) and recorded
    session endings."""
    from app.okta_events.processors import user_lifecycle

    monkeypatch.setenv("OKTA_EVENT_HOOK_SECRET", SECRET)
    monkeypatch.setenv("USER_SERVICE_TOKEN", TOKEN)
    monkeypatch.setenv("USER_SERVICE_URL", "http://user-service.test")
    state: dict[str, Any] = {
        "calls": [],
        "ended": [],
        "reads": [],
        "handler": lambda _: user_service_answer(),
        "okta_status": "PROVISIONED",
        "resets": [],
        "reset_error": None,
        "reset_result": True,
        "marked": [],
    }

    async def reset(okta_user_id: str, *, event_id: str) -> bool:
        state["resets"].append(okta_user_id)
        if state["reset_error"] is not None:
            raise state["reset_error"]
        return bool(state["reset_result"])

    monkeypatch.setattr(factor_reset, "reset_factors", reset)

    async def read_status(_config: Any, okta_user_id: str, **_kw: Any) -> RecoveryState | None:
        state["reads"].append(okta_user_id)
        answer = state["okta_status"]
        if isinstance(answer, BaseException):
            raise answer
        return None if answer is None else RecoveryState(answer, None, okta_user_id)

    monkeypatch.setattr(recovery_state_client, "get_account_state_by_okta_id", read_status)

    def handle(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/factors-reset"):
            state["marked"].append(request.url.path.split("/")[-2])
            return httpx.Response(204)
        state["calls"].append(request)
        response: httpx.Response = state["handler"](request)
        return response

    monkeypatch.setattr(
        user_lifecycle.httpx,
        "AsyncClient",
        lambda **kw: _RealAsyncClient(transport=httpx.MockTransport(handle), **kw),
    )

    async def end_sessions(user_uid: str) -> int:
        state["ended"].append(user_uid)
        return 1

    monkeypatch.setattr(onboard_users, "end_sessions_for_user", end_sessions)
    return state


def post(*events: dict[str, Any]) -> httpx.Response:
    with TestClient(app, raise_server_exceptions=False) as client:
        return client.post(
            URL,
            json={"eventType": "com.okta.event_hook", "data": {"events": list(events)}},
            headers={"Authorization": SECRET},
        )


@pytest.mark.parametrize(
    "event_type",
    [
        "user.lifecycle.suspend",
        "user.lifecycle.unsuspend",
        "user.lifecycle.deactivate",
        "user.lifecycle.delete.initiated",
    ],
)
def test_each_lifecycle_event_is_sent_to_the_user_service(
    env: dict[str, Any], event_type: str
) -> None:
    response = post(lifecycle(event_type))

    assert response.status_code == 200
    assert response.json() == {"received": 1}
    [call] = env["calls"]
    assert call.method == "POST"
    assert str(call.url) == "http://user-service.test/users/okta-status-events"
    assert call.headers["X-Service-Token"] == TOKEN
    assert json.loads(call.content) == {
        "okta_user_id": "00uTARGET",
        "okta_event_id": "evt-1",
        "event_type": event_type,
        "occurred_at": "2026-12-07T14:30:00+00:00",
    }
    # Their outcome is fixed: Okta is not asked.
    assert env["reads"] == []


@pytest.mark.parametrize("event_type", ["user.lifecycle.activate", "user.account.update_password"])
@pytest.mark.parametrize("okta_status", ["PROVISIONED", "ACTIVE"])
def test_activate_and_a_password_change_carry_the_okta_status_read_first(
    env: dict[str, Any], event_type: str, okta_status: str
) -> None:
    env["okta_status"] = okta_status

    response = post(lifecycle(event_type))

    assert response.status_code == 200
    assert env["reads"] == ["00uTARGET"]
    [call] = env["calls"]
    assert json.loads(call.content) == {
        "okta_user_id": "00uTARGET",
        "okta_event_id": "evt-1",
        "event_type": event_type,
        "occurred_at": "2026-12-07T14:30:00+00:00",
        "okta_status": okta_status,
    }


def test_an_activate_for_a_user_okta_no_longer_has_is_skipped(env: dict[str, Any]) -> None:
    env["okta_status"] = None

    assert post(lifecycle("user.lifecycle.activate")).status_code == 200
    assert env["calls"] == []


def test_an_okta_status_that_cannot_be_read_makes_okta_redeliver(env: dict[str, Any]) -> None:
    env["okta_status"] = httpx.ConnectTimeout("slow")

    assert post(lifecycle("user.lifecycle.activate")).status_code == 500
    assert env["calls"] == []


def test_without_the_invitation_service_the_event_is_logged_and_skipped(
    env: dict[str, Any], caplog: pytest.LogCaptureFixture
) -> None:
    env["okta_status"] = GatewayError("invitation service is not configured")

    assert post(lifecycle("user.account.update_password")).status_code == 200
    assert env["calls"] == []
    assert "no_okta_status" in caplog.text


def test_no_email_or_name_is_sent_or_logged(
    env: dict[str, Any], caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level("INFO")
    post(lifecycle("user.lifecycle.suspend"))

    assert "@example.com" not in env["calls"][0].content.decode()
    assert "@example.com" not in caplog.text
    assert "okta_event_processed" in caplog.text


@pytest.mark.parametrize(
    "event",
    [
        lifecycle("user.lifecycle.suspend", result="FAILURE"),
        lifecycle("user.lifecycle.suspend", okta_user_id=None),
        {**lifecycle("user.lifecycle.suspend"), "uuid": None},
        lifecycle("user.account.lock"),
    ],
)
def test_failed_incomplete_or_other_events_never_call_the_user_service(
    env: dict[str, Any], event: dict[str, Any]
) -> None:
    response = post(event)

    assert response.status_code == 200
    assert env["calls"] == []


def test_an_unknown_okta_user_is_acknowledged(env: dict[str, Any]) -> None:
    env["handler"] = lambda _: httpx.Response(404, json={"code": "not_found", "message": "x"})

    assert post(lifecycle("user.lifecycle.activate")).status_code == 200


@pytest.mark.parametrize("status_code", [500, 503, 408, 429])
def test_a_user_service_error_makes_okta_redeliver(env: dict[str, Any], status_code: int) -> None:
    env["handler"] = lambda _: httpx.Response(status_code, json={})

    assert post(lifecycle("user.lifecycle.suspend")).status_code == 500


@pytest.mark.parametrize("status_code", [401, 403, 422])
def test_a_permanent_refusal_is_logged_and_skipped(
    env: dict[str, Any], status_code: int, caplog: pytest.LogCaptureFixture
) -> None:
    env["handler"] = lambda _: httpx.Response(status_code, json={})

    assert post(lifecycle("user.lifecycle.suspend")).status_code == 200
    assert "okta_status_event_not_recorded" in caplog.text


def test_one_failing_event_does_not_stop_the_rest_of_the_batch(env: dict[str, Any]) -> None:
    def fail_the_first(request: httpx.Request) -> httpx.Response:
        if json.loads(request.content)["okta_event_id"] == "e1":
            return httpx.Response(503, json={})
        return user_service_answer()

    env["handler"] = fail_the_first

    response = post(
        lifecycle("user.lifecycle.suspend", "e1"),
        lifecycle("user.lifecycle.activate", "e2"),
    )

    assert response.status_code == 500  # Okta redelivers the batch
    assert [json.loads(c.content)["okta_event_id"] for c in env["calls"]] == ["e1", "e2"]


def test_an_unreachable_user_service_makes_okta_redeliver(env: dict[str, Any]) -> None:
    def refuse(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused", request=request)

    env["handler"] = refuse

    assert post(lifecycle("user.lifecycle.suspend")).status_code == 500


def test_without_a_user_service_token_the_event_is_logged_and_skipped(
    env: dict[str, Any], monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    monkeypatch.delenv("USER_SERVICE_TOKEN")

    assert post(lifecycle("user.lifecycle.suspend")).status_code == 200
    assert env["calls"] == []
    assert "not_configured" in caplog.text


@pytest.mark.parametrize(
    ("event_type", "before", "after"),
    [
        ("user.lifecycle.suspend", "active", "disabled"),
        ("user.lifecycle.deactivate", "active", "disabled"),
        ("user.lifecycle.delete.initiated", "active", "invited"),
    ],
)
def test_a_user_who_loses_access_has_their_sessions_ended(
    env: dict[str, Any], event_type: str, before: str, after: str
) -> None:
    env["handler"] = lambda _: user_service_answer("applied", before, after)

    assert post(lifecycle(event_type)).status_code == 200
    assert env["ended"] == ["11111111-1111-1111-1111-111111111111"]


def test_a_redelivery_still_ends_the_sessions_of_a_user_who_is_not_active(
    env: dict[str, Any],
) -> None:
    # The first delivery committed `disabled`, then failed before the sessions were ended.
    env["handler"] = lambda _: user_service_answer("applied", "active", "disabled", duplicate=True)

    assert post(lifecycle("user.lifecycle.suspend")).status_code == 200
    assert env["ended"] == ["11111111-1111-1111-1111-111111111111"]


@pytest.mark.parametrize(
    "answer",
    [
        user_service_answer("applied", "invited", "active"),  # activation
        user_service_answer("superseded", "active", "active"),
        user_service_answer("unchanged", "active", "active"),
    ],
)
def test_an_active_user_keeps_their_sessions(env: dict[str, Any], answer: httpx.Response) -> None:
    env["handler"] = lambda _: answer

    assert post(lifecycle("user.lifecycle.unsuspend")).status_code == 200
    assert env["ended"] == []


def test_a_batch_is_processed_in_order(env: dict[str, Any]) -> None:
    post(
        lifecycle("user.lifecycle.suspend", "e1"),
        lifecycle("user.lifecycle.unsuspend", "e2"),
    )

    assert [json.loads(c.content)["okta_event_id"] for c in env["calls"]] == ["e1", "e2"]


@pytest.mark.parametrize("after", ["invited", "active"])
def test_a_reactivation_resets_the_okta_factors(env: dict[str, Any], after: str) -> None:
    # Okta's deactivate kept the passkey; the reactivation wipes it, whether Okta ended it in
    # PROVISIONED (invited: the activation link) or ACTIVE (active: set-up at the next sign-in).
    env["handler"] = lambda _: user_service_answer("applied", "disabled", after)

    assert post(lifecycle("user.lifecycle.activate")).status_code == 200
    assert env["resets"] == ["00uTARGET"]


def test_a_redelivered_reactivation_resets_again_when_the_first_reset_was_not_recorded(
    env: dict[str, Any],
) -> None:
    # The first delivery failed at the reset: the redelivery carries its outcome and retries.
    env["handler"] = lambda _: user_service_answer("applied", "disabled", "invited", duplicate=True)

    assert post(lifecycle("user.lifecycle.activate", "evt-9")).status_code == 200
    assert env["resets"] == ["00uTARGET"]
    assert env["marked"] == ["evt-9"]


def test_a_redelivery_after_the_reset_was_recorded_does_not_wipe_a_new_passkey(
    env: dict[str, Any],
) -> None:
    # A late replay (Okta's console) of a reactivation whose reset is already done: the person
    # has set up a new passkey since, so it must not be reset again.
    env["handler"] = lambda _: user_service_answer(
        "applied", "disabled", "active", duplicate=True, factors_reset_at="2026-12-07T14:31:00Z"
    )

    assert post(lifecycle("user.lifecycle.activate")).status_code == 200
    assert env["resets"] == []
    assert env["marked"] == []


def test_a_done_reset_is_recorded_on_the_event(env: dict[str, Any]) -> None:
    env["handler"] = lambda _: user_service_answer("applied", "disabled", "invited")

    assert post(lifecycle("user.lifecycle.activate", "evt-7")).status_code == 200
    assert env["marked"] == ["evt-7"]


def test_a_reset_that_cannot_be_done_is_logged_as_an_error_and_not_recorded(
    env: dict[str, Any], caplog: pytest.LogCaptureFixture
) -> None:
    # Not configured, refused, or no such Okta user: a retry would not help, but the person may
    # keep their old passkey, so it is an ERROR that can be alerted on.
    env["handler"] = lambda _: user_service_answer("applied", "disabled", "invited")
    env["reset_result"] = False

    assert post(lifecycle("user.lifecycle.activate", "evt-8")).status_code == 200
    assert env["marked"] == []
    assert any(
        r.levelname == "ERROR" and "okta_factor_reset_skipped" in r.getMessage()
        for r in caplog.records
    )


def test_an_event_without_a_published_time_is_skipped_not_dated_now(env: dict[str, Any]) -> None:
    # Without Okta's time the event cannot be placed in order; dating it now could supersede
    # genuinely newer events.
    event = lifecycle("user.lifecycle.suspend")
    del event["published"]

    assert post(event).status_code == 200
    assert env["calls"] == []


@pytest.mark.parametrize(
    ("event_type", "outcome", "before", "after"),
    [
        # Okta refuses factor calls on a deactivated user: nothing is tried at deactivate.
        ("user.lifecycle.deactivate", "applied", "active", "disabled"),
        # A new invitation: nothing to wipe.
        ("user.lifecycle.activate", "unchanged", "invited", "invited"),
        # A redelivered reactivation after the person set up again: keep the new set-up.
        ("user.lifecycle.activate", "superseded", "disabled", "active"),
        # Suspend is the temporary block: it keeps everything.
        ("user.lifecycle.suspend", "applied", "active", "disabled"),
        ("user.lifecycle.unsuspend", "applied", "disabled", "active"),
    ],
)
def test_no_reset_unless_a_reactivation_took_effect(
    env: dict[str, Any], event_type: str, outcome: str, before: str, after: str
) -> None:
    env["handler"] = lambda _: user_service_answer(outcome, before, after)

    assert post(lifecycle(event_type)).status_code == 200
    assert env["resets"] == []


def test_a_failed_reset_makes_okta_redeliver(env: dict[str, Any]) -> None:
    env["handler"] = lambda _: user_service_answer("applied", "disabled", "invited")
    env["reset_error"] = factor_reset.FactorResetError("down")

    assert post(lifecycle("user.lifecycle.activate")).status_code == 500
