"""How the runner's answer is read: which statuses are about the message and which are not."""

from __future__ import annotations

import httpx
import pytest

from app.ingest.forwarder import Verdict, _read
from testing.ingest_fakes import FakeAuth

D, P, C, U = Verdict.DELIVERED, Verdict.PERMANENT, Verdict.RETRY_CONFLICT, Verdict.RETRY_UNAVAILABLE


@pytest.mark.parametrize(
    ("status", "code", "verdict"),
    [
        (202, None, D),
        (200, None, D),
        (400, "bad_request", P),
        (413, "payload_too_large", P),
        (422, "unknown_event_type", P),
        (409, "no_workflow", C),
        (404, "onboarding_not_found", C),
        (404, None, U),
        (404, "something_else", U),
        (401, "unauthorized", U),
        (403, "service_not_allowed", U),
        (405, None, U),
        (408, None, U),
        (415, None, U),
        (429, None, U),
        (301, None, U),
        (302, None, U),
        (500, None, U),
        (502, None, U),
        (503, None, U),
    ],
)
def test_each_status_has_one_verdict(status: int, code: str | None, verdict: Verdict) -> None:
    assert _read(status, code).verdict is verdict


@pytest.mark.parametrize(
    ("body", "expected"),
    [
        ({"error": {"code": "unknown_event_type"}}, "unknown_event_type"),
        ({"error": {"code": "<html>proxy error page</html>"}}, None),
        ({"error": {"code": "x" * 65}}, None),
        ({"error": {"code": "Has Spaces"}}, None),
        ({"error": {"code": 42}}, None),
    ],
)
def test_only_a_short_token_is_taken_as_the_runners_error_code(
    body: dict[str, object], expected: str | None
) -> None:
    """The code reaches a log line and a dead-letter header: free text from a proxy must not."""
    import httpx

    from app.ingest.forwarder import _error_code

    assert _error_code(httpx.Response(422, json=body)) == expected


def test_an_ignored_event_is_delivered_not_retried() -> None:
    """The runner answers 202 ``ignored`` for an existing customer: the message is done."""
    assert _read(202, None).verdict is D


@pytest.mark.parametrize(
    ("body", "expected"),
    [
        ({"status": "ignored", "reason": "existing_customer"}, "existing_customer"),
        ({"status": "accepted"}, None),
        ({"status": "ignored", "reason": "<html>"}, None),
        ({"status": "ignored", "reason": 7}, None),
    ],
)
def test_the_ignored_reason_is_read_only_as_a_short_token(
    body: dict[str, object], expected: str | None
) -> None:
    import httpx

    from app.ingest.forwarder import _ignored_reason

    assert _ignored_reason(httpx.Response(202, json=body)) == expected


async def test_a_200_duplicate_is_delivered_and_marked_so_it_can_be_logged() -> None:
    from app.ingest.contract import SourceMessage
    from app.ingest.forwarder import Forwarder
    from app.ingest.mapper import map_message
    from testing.ingest_helpers import start_message

    event = map_message(SourceMessage.model_validate(start_message()))

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"status": "duplicate"})

    async with httpx.AsyncClient(
        transport=httpx.MockTransport(handler), base_url="http://runner"
    ) as client:
        outcome = await Forwarder(client, FakeAuth()).forward(event)
    assert outcome.verdict is Verdict.DELIVERED and outcome.duplicate


def _event():  # type: ignore[no-untyped-def]
    from app.ingest.contract import SourceMessage
    from app.ingest.mapper import map_message
    from testing.ingest_helpers import start_message

    return map_message(SourceMessage.model_validate(start_message()))


async def _forward(handler, auth):  # type: ignore[no-untyped-def]
    from app.ingest.forwarder import Forwarder

    async with httpx.AsyncClient(
        transport=httpx.MockTransport(handler), base_url="http://runner"
    ) as client:
        return await Forwarder(client, auth).forward(_event())


async def test_the_call_carries_the_bearer_token_and_no_service_key() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(202, json={"status": "accepted"})

    auth = FakeAuth()
    outcome = await _forward(handler, auth)
    assert outcome.verdict is Verdict.DELIVERED
    assert seen[0].headers["authorization"] == "Bearer token-1"
    assert "x-service-token" not in seen[0].headers
    assert auth.invalidated == 0


async def test_a_401_gets_a_new_token_and_one_more_try() -> None:
    sent: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        sent.append(request.headers["authorization"])
        status = 401 if len(sent) == 1 else 202
        return httpx.Response(status, json={"status": "accepted"})

    auth = FakeAuth()
    outcome = await _forward(handler, auth)
    assert outcome.verdict is Verdict.DELIVERED
    assert sent == ["Bearer token-1", "Bearer token-2"] and auth.invalidated == 1


async def test_a_second_401_is_not_retried_in_a_loop() -> None:
    calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(401)

    auth = FakeAuth()
    outcome = await _forward(handler, auth)
    assert calls == 2 and auth.invalidated == 1
    assert outcome.verdict is Verdict.RETRY_UNAVAILABLE and outcome.status == 401


async def test_no_token_means_a_retry_and_no_call_to_the_runner() -> None:
    from integration_core import AuthError

    calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(202)

    auth = FakeAuth(AuthError("refused", adapter="ingest_runner", operation="oauth_token"))
    outcome = await _forward(handler, auth)
    assert calls == 0 and outcome.verdict is Verdict.RETRY_UNAVAILABLE


async def test_the_real_token_client_fetches_caches_and_refreshes() -> None:
    """The client-credentials grant against a fake token endpoint: one fetch is reused, a 401
    drops it, and a failing endpoint is an error and not a call without a token."""
    from integration_core import OAuthClientCredentials, OAuthConfig, RetryableError

    fetched = 0
    forms: list[str] = []

    def idp(request: httpx.Request) -> httpx.Response:
        nonlocal fetched
        if request.url.host == "idp.example":
            fetched += 1
            forms.append(request.content.decode())
            if fetched > 3:
                return httpx.Response(503)
            return httpx.Response(
                200,
                json={"access_token": f"jwt-{fetched}", "expires_in": 3600, "token_type": "bearer"},
            )
        return httpx.Response(401 if request.headers["authorization"] == "Bearer jwt-1" else 202)

    config = OAuthConfig("https://idp.example/token", "ingest", "s" * 24, scope="runner.events")
    async with httpx.AsyncClient(transport=httpx.MockTransport(idp)) as http:
        auth = OAuthClientCredentials(config, http, adapter="ingest_runner")
        assert (await auth.headers())["Authorization"] == "Bearer jwt-1"
        assert (await auth.headers())["Authorization"] == "Bearer jwt-1"
        assert fetched == 1, "cached until shortly before it expires"
        assert "grant_type=client_credentials" in forms[0] and "scope=runner.events" in forms[0]
        from app.ingest.forwarder import Forwarder

        client = httpx.AsyncClient(transport=httpx.MockTransport(idp), base_url="https://runner")
        outcome = await Forwarder(client, auth).forward(_event())
        assert outcome.verdict is Verdict.DELIVERED and fetched == 2, "refreshed once after a 401"
        await auth.invalidate()
        await auth.headers()  # fetch 3
        await auth.invalidate()
        with pytest.raises(RetryableError):
            await auth.headers()  # the endpoint is down
        await client.aclose()
