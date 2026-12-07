"""What Okta answers is recorded, without secrets, emails or bodies."""

from __future__ import annotations

import json
from pathlib import Path

import httpx
import pytest
from okta_client.response_log import OktaResponseLog, endpoint_template
from okta_client.retry import RetryPolicy
from okta_client.users_api import OktaError, OktaUsersApiClient


def test_user_ids_and_logins_never_appear_in_the_endpoint() -> None:
    assert endpoint_template("/api/v1/users") == "/api/v1/users"
    assert (
        endpoint_template("/api/v1/users/00u1/lifecycle/activate")
        == "/api/v1/users/{id}/lifecycle/activate"
    )
    assert endpoint_template("/api/v1/users/a%40b.com") == "/api/v1/users/{id}"


def _lines(path: Path) -> list[dict[str, object]]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]


async def test_an_okta_error_is_written_to_the_file(tmp_path: Path) -> None:
    def handle(_: httpx.Request) -> httpx.Response:
        return httpx.Response(
            403,
            json={
                "errorCode": "user_activation_failure_due_to_limit",
                "errorSummary": "The org has reached to the maximum allowed active users.",
                "activationToken": "SECRET-ACTIVATION-TOKEN",
            },
        )

    path = tmp_path / "logs" / "okta.log"
    http = httpx.AsyncClient(
        base_url="https://okta.test",
        transport=httpx.MockTransport(handle),
        headers={"Authorization": "SSWS SECRET-API-TOKEN"},
    )
    client = OktaUsersApiClient(http, OktaResponseLog(str(path)))

    with pytest.raises(OktaError):
        await client.activate_and_send_email("00u1")

    [entry] = _lines(path)
    assert entry["status_code"] == 403
    assert entry["endpoint"] == "/api/v1/users/{id}/lifecycle/activate"
    assert entry["okta_error_code"] == "user_activation_failure_due_to_limit"
    assert "maximum allowed active users" in str(entry["okta_error_summary"])
    text = path.read_text(encoding="utf-8")
    assert "SECRET-API-TOKEN" not in text
    assert "SECRET-ACTIVATION-TOKEN" not in text
    assert "00u1" not in text


async def test_a_success_and_a_network_failure_are_both_recorded(tmp_path: Path) -> None:
    calls = {"n": 0}

    def handle(request: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        if calls["n"] == 1:
            return httpx.Response(200, json={"id": "00u1", "status": "STAGED"})
        raise httpx.ConnectError("boom", request=request)

    path = tmp_path / "okta.log"
    client = OktaUsersApiClient(
        httpx.AsyncClient(base_url="https://okta.test", transport=httpx.MockTransport(handle)),
        OktaResponseLog(str(path)),
        retry=RetryPolicy(max_retries=0),  # one failed exchange, one log line
    )
    await client.get_user("someone@example.com")
    with pytest.raises(OktaError):
        await client.get_user("someone@example.com")

    ok, failed = _lines(path)
    assert ok["status_code"] == 200
    assert failed["status_code"] is None
    assert failed["failure"] == "ConnectError"
    assert "someone@example.com" not in path.read_text(encoding="utf-8")


def test_an_unwritable_log_file_does_not_break_anything(tmp_path: Path) -> None:
    blocker = tmp_path / "file"
    blocker.write_text("x")
    log = OktaResponseLog(str(blocker / "nested" / "okta.log"))  # parent is a file: cannot mkdir
    log.record(method="GET", path="/api/v1/users/x", status_code=200, duration_ms=1.0)
