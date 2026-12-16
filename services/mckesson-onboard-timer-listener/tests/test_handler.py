from __future__ import annotations

import json
from typing import Any

import httpx
import pytest
from app.config import Settings
from app.handler import deliver

CASE = "11111111-1111-1111-1111-111111111111"
KEY = "k" * 24
BODY = {
    "event_type": "workflow.timer.s02_reminder.due",
    "onboarding_id": CASE,
    "dedupe_key": "outbox-key-9",
}


def _settings() -> Settings:
    return Settings(
        runner_url="http://runner:8004",
        runner_timer_key=KEY,
        servicebus_namespace="x.servicebus.windows.net",
        servicebus_queue="timers",
    )


def _client(
    status: int | Exception, seen: list[httpx.Request], answer: dict[str, Any] | None = None
) -> httpx.AsyncClient:
    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        if isinstance(status, Exception):
            raise status
        return httpx.Response(status, json=answer or {})

    return httpx.AsyncClient(transport=httpx.MockTransport(handler))


async def _outcome(
    status: int | Exception, body: Any = BODY, answer: dict[str, Any] | None = None
) -> tuple[str, list[httpx.Request]]:
    seen: list[httpx.Request] = []
    async with _client(status, seen, answer) as http:
        return await deliver(body, http=http, settings=_settings()), seen


@pytest.mark.parametrize("status", [200, 202])
async def test_accepted_and_duplicate_complete(status: int) -> None:
    assert (await _outcome(status))[0] == "complete"


@pytest.mark.parametrize("status", [401, 403, 408, 409, 429, 500, 503])
async def test_a_failure_the_runner_may_recover_from_retries(status: int) -> None:
    assert (await _outcome(status))[0] == "retry"


async def test_a_connection_error_retries() -> None:
    assert (await _outcome(httpx.ConnectError("down")))[0] == "retry"


async def test_a_timeout_retries() -> None:
    assert (await _outcome(httpx.ReadTimeout("slow")))[0] == "retry"


@pytest.mark.parametrize("status", [400, 404, 413, 422])
async def test_a_refusal_the_runner_will_always_repeat_dead_letters(status: int) -> None:
    assert (await _outcome(status))[0] == "dead_letter"


@pytest.mark.parametrize(
    "body",
    [
        {k: v for k, v in BODY.items() if k != "onboarding_id"},
        {**BODY, "onboarding_id": "not-a-uuid"},
        {k: v for k, v in BODY.items() if k != "dedupe_key"},
        ["not", "an", "object"],
    ],
)
async def test_a_message_that_cannot_be_posted_dead_letters_without_calling_the_runner(
    body: Any,
) -> None:
    outcome, seen = await _outcome(202, body)
    assert outcome == "dead_letter"
    assert seen == []


async def test_the_request_carries_the_timer_key_and_the_same_dedupe_key() -> None:
    _, [request] = await _outcome(202)
    assert str(request.url) == "http://runner:8004/timer-events"
    assert request.headers["x-service-token"] == KEY
    assert json.loads(request.content) == {
        "event_type": "workflow.timer.s02_reminder.due",
        "onboarding_id": CASE,
        "dedupe_key": "outbox-key-9",
    }


async def test_the_runner_key_never_appears_in_a_log_line(
    capsys: pytest.CaptureFixture[str],
) -> None:
    await _outcome(503)
    await _outcome(202)
    captured = capsys.readouterr()
    assert KEY not in captured.out + captured.err


async def test_a_message_that_is_not_valid_is_logged_at_error(
    caplog: pytest.LogCaptureFixture,
) -> None:
    await _outcome(202, ["not", "an", "object"])
    levels = [r.levelname for r in caplog.records if "timer_dead_lettered" in r.getMessage()]
    assert levels == ["ERROR"]


@pytest.mark.parametrize(
    ("status", "answer", "duplicate", "ignored"),
    [
        (202, {"status": "accepted"}, False, False),
        (200, {"status": "duplicate"}, True, False),
        (200, {"status": "ignored"}, False, True),
    ],
)
async def test_the_log_tells_a_duplicate_from_an_ignored_timer(
    caplog: pytest.LogCaptureFixture,
    status: int,
    answer: dict[str, Any],
    duplicate: bool,
    ignored: bool,
) -> None:
    assert (await _outcome(status, answer=answer))[0] == "complete"
    [record] = [r for r in caplog.records if "timer_forwarded" in r.getMessage()]
    message = record.getMessage()
    assert f"'duplicate': {duplicate}" in message
    assert f"'ignored': {ignored}" in message
