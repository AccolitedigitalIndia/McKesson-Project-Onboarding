"""What `_call` hands back and forwards (no database: a stand-in transport, a stand-in person).

* repeated query parameters are kept (``?a=1&a=2``), not collapsed to the last one;
* ETag and Cache-Control of the answer, and the caller's If-None-Match, pass through;
* an upstream 5xx never reaches the browser with its own text: the status stays, the body is the
  standard error envelope with the reference of this request.
"""

from __future__ import annotations

import json
import uuid
from types import SimpleNamespace
from typing import Any

import httpx
import pytest
from app.routes.wf_runner import _ALLOWED
from app.routes.workflow import _call
from mckesson_logging import bind_request_context, clear_request_context

PERSON = uuid.uuid4()


@pytest.fixture(autouse=True)
def services(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("WORKFLOW_RUNNER_URL", "http://worker.test")
    monkeypatch.setenv("WORKFLOW_RUNNER_TOKEN", "w" * 24)
    monkeypatch.setenv("CONFIGURATOR_SERVICE_URL", "http://configurator.test")
    monkeypatch.setenv("CONFIGURATOR_SERVICE_TOKEN", "c" * 24)


def _staff() -> Any:
    return SimpleNamespace(user_uid=PERSON, tenant_uids=[])


def _client(seen: list[httpx.Request], answer: httpx.Response) -> httpx.AsyncClient:
    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return answer

    return httpx.AsyncClient(transport=httpx.MockTransport(handler))


async def test_a_repeated_query_parameter_is_kept() -> None:
    seen: list[httpx.Request] = []
    async with _client(seen, httpx.Response(200, json={})) as client:
        await _call(
            client,
            _staff(),
            "GET",
            "/tasks",
            route="t",
            params=[("status", "open"), ("status", "done"), ("onboarding_id", "x")],
        )
    assert seen[0].url.params.get_list("status") == ["open", "done"]
    assert seen[0].url.params["onboarding_id"] == "x"


async def test_etag_and_cache_control_pass_through_and_if_none_match_is_sent() -> None:
    seen: list[httpx.Request] = []
    answer = httpx.Response(
        200,
        json={"a": 1},
        headers={"ETag": '"abc"', "Cache-Control": "private, max-age=0", "X-Other": "no"},
    )
    async with _client(seen, answer) as client:
        out = await _call(
            client,
            _staff(),
            "GET",
            "/configurator/workflows",
            route="t",
            configurator=True,
            if_none_match='"abc"',
        )
    assert seen[0].headers["if-none-match"] == '"abc"'
    assert out.headers["etag"] == '"abc"' and out.headers["cache-control"] == "private, max-age=0"
    assert "x-other" not in out.headers


async def test_if_none_match_is_not_invented() -> None:
    seen: list[httpx.Request] = []
    async with _client(seen, httpx.Response(200, json={})) as client:
        await _call(client, _staff(), "GET", "/x", route="t")
    assert "if-none-match" not in seen[0].headers


@pytest.mark.parametrize("configurator", [True, False])
@pytest.mark.parametrize("status", [500, 501, 502, 503, 504])
async def test_an_upstream_5xx_keeps_its_status_but_not_its_text(
    configurator: bool, status: int
) -> None:
    secret = "Traceback: password authentication failed for user postgres"
    clear_request_context()
    bind_request_context(request_id="req-123")
    try:
        seen: list[httpx.Request] = []
        answer = httpx.Response(status, json={"error": {"message": secret}})
        async with _client(seen, answer) as client:
            out = await _call(client, _staff(), "GET", "/x", route="t", configurator=configurator)
    finally:
        clear_request_context()
    assert out.status_code == status
    body = json.loads(bytes(out.body))
    assert secret not in bytes(out.body).decode()
    # an upstream that is down or overloaded says so; any other 5xx stays the generic error
    assert body["error"]["code"] == (
        "upstream_unavailable" if status in (502, 503, 504) else "internal_error"
    )
    assert body["error"]["reference"] == "req-123"


async def test_retry_after_of_an_unavailable_upstream_is_passed_on() -> None:
    seen: list[httpx.Request] = []
    answer = httpx.Response(503, headers={"Retry-After": "30"}, json={"error": {"code": "x"}})
    async with _client(seen, answer) as client:
        out = await _call(client, _staff(), "GET", "/x", route="t")
    assert out.status_code == 503 and out.headers["retry-after"] == "30"
    plain = httpx.Response(500, headers={"Retry-After": "30"}, json={})
    async with _client(seen, plain) as client:
        out = await _call(client, _staff(), "GET", "/x", route="t")
    assert "retry-after" not in out.headers  # only for an unavailable upstream


async def test_the_upstream_error_code_is_logged_but_never_its_message(
    caplog: pytest.LogCaptureFixture,
) -> None:
    secret = "Traceback: password authentication failed"
    answer = httpx.Response(503, json={"error": {"code": "config_unavailable", "message": secret}})
    seen: list[httpx.Request] = []
    with caplog.at_level("INFO"):
        async with _client(seen, answer) as client:
            await _call(client, _staff(), "GET", "/x", route="t")
    text = " ".join(r.getMessage() + str(getattr(r, "__dict__", "")) for r in caplog.records)
    assert "config_unavailable" in text
    assert secret not in text


async def test_a_4xx_keeps_its_body_for_the_screen() -> None:
    seen: list[httpx.Request] = []
    answer = httpx.Response(409, json={"error": {"code": "not_a_draft", "message": "m"}})
    async with _client(seen, answer) as client:
        out = await _call(client, _staff(), "POST", "/x", route="t")
    assert out.status_code == 409 and json.loads(bytes(out.body))["error"]["code"] == "not_a_draft"


def test_every_segment_serves_only_the_methods_the_callee_has() -> None:
    assert "event-types" not in _ALLOWED  # nothing in the console uses it
    assert _ALLOWED["cases"] == frozenset({"GET", "POST"})
    assert "DELETE" not in _ALLOWED["cases"] and "PATCH" not in _ALLOWED["cases"]
    assert _ALLOWED["events"] == frozenset({"POST"})
    assert _ALLOWED["documents"] == frozenset({"POST"})
    for read_only in ("start-options", "salesforce-id", "tenant-code", "inbox", "staff"):
        assert _ALLOWED[read_only] == frozenset({"GET"}), read_only
    assert {"PATCH", "DELETE", "PUT"} <= _ALLOWED["configurator"]
