"""OktaUsersApiClient retries a rate limit, 5xx and transport failures, and fails fast on the rest.

Okta is a scripted fake (httpx.MockTransport). Sleeping is replaced by a function that records the
wait, so the tests run instantly and can assert on the exact delays.
"""

from __future__ import annotations

import json
import random
from pathlib import Path
from typing import Any

import httpx
import pytest
import structlog
from okta_client.oauth import OktaTokenError
from okta_client.response_log import OktaResponseLog
from okta_client.retry import RetryPolicy
from okta_client.users_api import (
    OktaAuthError,
    OktaError,
    OktaOutcomeUnknownError,
    OktaRateLimitError,
    OktaUnavailableError,
    OktaUserExistsError,
    OktaUsersApiClient,
)

TOKEN = "00-SECRET-API-TOKEN"
EMAIL = "someone@example.com"
RATE_LIMIT_BODY = {
    "errorCode": "E0000047",
    "errorSummary": "API call exceeded rate limit due to too many requests.",
}
USER = {"id": "00u1", "status": "STAGED"}

Step = httpx.Response | Exception


class Fake:
    """Answers each request with the next scripted step; the last step repeats."""

    def __init__(self, *steps: Step) -> None:
        self.steps = list(steps)
        self.calls = 0

    def __call__(self, request: httpx.Request) -> httpx.Response:
        step = self.steps[min(self.calls, len(self.steps) - 1)]
        self.calls += 1
        if isinstance(step, Exception):
            raise step
        return step


class ListSink:
    def __init__(self) -> None:
        self.records: list[dict[str, Any]] = []

    def submit(self, record: dict[str, Any]) -> None:
        self.records.append(record)


def make(
    fake: Fake,
    *,
    policy: RetryPolicy | None = None,
    sleeps: list[float] | None = None,
    response_log: OktaResponseLog | None = None,
    sink: ListSink | None = None,
) -> OktaUsersApiClient:
    async def fake_sleep(seconds: float) -> None:
        if sleeps is not None:
            sleeps.append(seconds)

    http = httpx.AsyncClient(
        base_url="https://okta.test",
        headers={"Authorization": f"SSWS {TOKEN}"},
        transport=httpx.MockTransport(fake),
    )
    return OktaUsersApiClient(
        http,
        response_log,
        sink,
        retry=policy or RetryPolicy(jitter=False),
        sleep=fake_sleep,
        rng=random.Random(0),
        clock=lambda: 1000.0,
    )


def limited(**headers: str) -> httpx.Response:
    return httpx.Response(429, json=RATE_LIMIT_BODY, headers=headers)


def ok() -> httpx.Response:
    return httpx.Response(200, json=USER)


# --- rate limit ---------------------------------------------------------------------------------


async def test_a_rate_limit_waits_as_told_and_retries() -> None:
    fake, sleeps = Fake(limited(**{"retry-after": "2"}), ok()), []
    user = await make(fake, sleeps=sleeps).get_user(EMAIL)
    assert user == {"id": "00u1", "status": "STAGED"}
    assert fake.calls == 2
    assert sleeps == [2.0]


async def test_the_rate_limit_reset_time_is_used_when_there_is_no_retry_after() -> None:
    fake, sleeps = Fake(limited(**{"x-rate-limit-reset": "1003"}), ok()), []
    await make(fake, sleeps=sleeps).get_user(EMAIL)
    assert sleeps == [3.0]  # the fake clock says 1000


async def test_without_a_hint_the_wait_backs_off() -> None:
    fake, sleeps = Fake(limited(), limited(), limited(), ok()), []
    await make(fake, sleeps=sleeps).get_user(EMAIL)
    assert fake.calls == 4
    assert sleeps == [0.5, 1.0, 2.0]


async def test_a_rate_limit_that_never_ends_gives_up_with_a_typed_error() -> None:
    fake, sleeps = Fake(limited()), []
    with pytest.raises(OktaRateLimitError) as caught:
        await make(fake, sleeps=sleeps).get_user(EMAIL)
    assert fake.calls == 4  # the first try and 3 retries
    assert len(sleeps) == 3
    assert sum(sleeps) <= 10.0
    assert caught.value.status_code == 429
    assert caught.value.code == "E0000047"


async def test_a_wait_longer_than_the_budget_is_not_started() -> None:
    fake, sleeps = Fake(limited(**{"retry-after": "60"})), []
    with pytest.raises(OktaRateLimitError):
        await make(fake, sleeps=sleeps).get_user(EMAIL)
    assert fake.calls == 1
    assert sleeps == []


async def test_the_budget_counts_all_waits_together() -> None:
    fake, sleeps = Fake(limited(**{"retry-after": "6"})), []
    with pytest.raises(OktaRateLimitError):
        await make(fake, sleeps=sleeps).get_user(EMAIL)
    assert sleeps == [6.0]  # a second 6 s would make 12 s, over the 10 s budget
    assert fake.calls == 2


async def test_retries_can_be_switched_off() -> None:
    fake = Fake(limited(**{"retry-after": "1"}))
    with pytest.raises(OktaRateLimitError):
        await make(fake, policy=RetryPolicy(max_retries=0)).get_user(EMAIL)
    assert fake.calls == 1


# --- server errors and transport failures -------------------------------------------------------


@pytest.mark.parametrize("status", [500, 502, 503, 504])
async def test_a_server_error_is_retried(status: int) -> None:
    fake, sleeps = Fake(httpx.Response(status), ok()), []
    await make(fake, sleeps=sleeps).get_user(EMAIL)
    assert fake.calls == 2
    assert sleeps == [0.5]


async def test_a_server_error_that_never_ends_raises_unavailable() -> None:
    fake = Fake(httpx.Response(502, json={"errorCode": "E0000009"}))
    with pytest.raises(OktaUnavailableError) as caught:
        await make(fake).get_user(EMAIL)
    assert fake.calls == 4
    assert caught.value.status_code == 502
    assert not isinstance(caught.value, OktaRateLimitError)


async def test_a_timeout_is_retried() -> None:
    fake = Fake(httpx.ReadTimeout("slow"), ok())
    assert (await make(fake).get_user(EMAIL))["id"] == "00u1"
    assert fake.calls == 2


async def test_a_dropped_connection_that_never_returns_raises_unavailable() -> None:
    fake = Fake(httpx.ConnectError("refused"))
    with pytest.raises(OktaUnavailableError) as caught:
        await make(fake).get_user(EMAIL)
    assert fake.calls == 4
    assert caught.value.status_code is None


async def test_a_create_that_timed_out_but_went_through_is_reported_as_existing() -> None:
    """A POST is retried after a timeout; if Okta did create the user, the retry says so."""
    exists = httpx.Response(
        400,
        json={
            "errorCode": "E0000001",
            "errorSummary": "Api validation failed: login",
            "errorCauses": [{"errorSummary": "login: An object with this field already exists"}],
        },
    )
    fake = Fake(httpx.ReadTimeout("slow"), exists)
    with pytest.raises(OktaUserExistsError):
        await make(fake).create_staged_user(email=EMAIL, first_name="A", last_name="B")
    assert fake.calls == 2


async def test_a_server_error_ignores_the_rate_limit_reset_header() -> None:
    """Okta sends X-Rate-Limit-Reset on every response; on a 5xx it must not set the wait."""
    far = httpx.Response(503, headers={"x-rate-limit-reset": "1060"})  # fake clock says 1000
    fake, sleeps = Fake(far, ok()), []
    await make(fake, sleeps=sleeps).get_user(EMAIL)
    assert fake.calls == 2
    assert sleeps == [0.5]


# --- calls with a side effect (activation emails) -----------------------------------------------


@pytest.mark.parametrize("call", ["activate_and_send_email", "resend_activation"])
@pytest.mark.parametrize(
    "step",
    [httpx.Response(503), httpx.Response(500), httpx.ReadTimeout("lost reply")],
)
async def test_an_activation_is_not_repeated_when_it_may_have_gone_through(
    call: str, step: Step
) -> None:
    fake = Fake(step, httpx.Response(200, json={}))
    with pytest.raises(OktaOutcomeUnknownError):  # an outage, and Okta may have acted (MPL344-D11)
        await getattr(make(fake), call)("00u1")
    assert fake.calls == 1


@pytest.mark.parametrize("call", ["activate_and_send_email", "resend_activation"])
@pytest.mark.parametrize("status", [500, 502, 503, 504])
async def test_a_server_error_on_an_activation_is_unavailable_with_its_details(
    call: str, status: int
) -> None:
    fake = Fake(httpx.Response(status, json={"errorCode": "E0000009"}))
    with pytest.raises(OktaOutcomeUnknownError) as caught:
        await getattr(make(fake), call)("00u1")
    assert isinstance(caught.value, OktaUnavailableError)
    assert fake.calls == 1  # not repeated: a second email could go out
    assert caught.value.status_code == status
    assert caught.value.code == "E0000009"
    assert not isinstance(caught.value, OktaRateLimitError)


@pytest.mark.parametrize("call", ["activate_and_send_email", "resend_activation"])
async def test_an_activation_is_retried_after_a_rate_limit(call: str) -> None:
    fake, sleeps = Fake(limited(**{"retry-after": "2"}), httpx.Response(200, json={})), []
    await getattr(make(fake, sleeps=sleeps), call)("00u1")
    assert fake.calls == 2
    assert sleeps == [2.0]


async def test_an_activation_is_retried_when_the_connection_was_never_made() -> None:
    fake = Fake(httpx.ConnectError("refused"), httpx.Response(200, json={}))
    await make(fake).activate_and_send_email("00u1")
    assert fake.calls == 2


# --- errors that waiting cannot fix -------------------------------------------------------------


async def test_a_bad_token_is_not_retried() -> None:
    body = {"errorCode": "E0000011", "errorSummary": "Invalid token provided"}
    fake = Fake(httpx.Response(401, json=body, headers={"x-okta-request-id": "req-1"}))
    with pytest.raises(OktaAuthError) as caught:
        await make(fake).get_user(EMAIL)
    assert fake.calls == 1
    assert caught.value.status_code == 401
    assert caught.value.code == "E0000011"
    assert caught.value.request_id == "req-1"


@pytest.mark.parametrize("status", [400, 403, 404, 409])
async def test_other_client_errors_are_not_retried_and_keep_their_details(status: int) -> None:
    body = {"errorCode": "E0000099", "errorSummary": "nope"}
    fake = Fake(httpx.Response(status, json=body))
    with pytest.raises(OktaError) as caught:
        await make(fake).get_user(EMAIL)
    assert fake.calls == 1
    assert type(caught.value) is OktaError  # a plain error: no special class for these
    assert caught.value.status_code == status
    assert caught.value.code == "E0000099"


async def test_an_existing_user_is_still_reported_without_retrying() -> None:
    body = {"errorCode": "E0000001", "errorSummary": "login: already exists"}
    fake = Fake(httpx.Response(400, json=body))
    with pytest.raises(OktaUserExistsError):
        await make(fake).create_staged_user(email=EMAIL, first_name="A", last_name="B")
    assert fake.calls == 1


# --- what gets logged ---------------------------------------------------------------------------


async def test_each_retry_is_logged_without_the_email_or_the_token() -> None:
    fake = Fake(limited(**{"retry-after": "1"}), httpx.ReadTimeout("slow"), ok())
    with structlog.testing.capture_logs() as logs:
        await make(fake).get_user(EMAIL)
    retries = [entry for entry in logs if entry["event"] == "okta_request_retry"]
    assert len(retries) == 2
    first, second = retries
    assert (first["retry"], first["delay_ms"], first["status_code"]) == (1, 1000, 429)
    assert first["okta_error_code"] == "E0000047"
    assert first["path"] == "/api/v1/users/{id}"  # the login in the URL is never logged
    assert (second["retry"], second["failure"]) == (2, "ReadTimeout")
    everything = json.dumps(logs, default=str)
    assert EMAIL not in everything
    assert TOKEN not in everything


async def test_every_attempt_is_written_to_the_response_log_and_the_archive(tmp_path: Path) -> None:
    path, sink = tmp_path / "okta.log", ListSink()
    fake = Fake(limited(), httpx.ReadTimeout("slow"), ok())
    client = make(fake, response_log=OktaResponseLog(str(path)), sink=sink)
    await client.get_user(EMAIL)

    lines = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]
    assert [line["status_code"] for line in lines] == [429, None, 200]
    assert len(sink.records) == 3
    assert EMAIL not in path.read_text(encoding="utf-8")


def test_the_defaults_are_three_retries_and_a_ten_second_budget() -> None:
    policy = RetryPolicy()
    assert (policy.max_retries, policy.max_total_wait) == (3, 10.0)


async def test_a_custom_policy_is_respected() -> None:
    fake, sleeps = Fake(limited()), []
    policy = RetryPolicy(max_retries=1, base_delay=2.0, max_delay=2.0, jitter=False)
    with pytest.raises(OktaRateLimitError):
        await make(fake, policy=policy, sleeps=sleeps).get_user(EMAIL)
    assert fake.calls == 2
    assert sleeps == [2.0]


# --- access token fetch -------------------------------------------------------------------------


class StubTokens:
    """A token provider that fails with the scripted errors, then hands out a token."""

    dpop_enabled = False

    def __init__(self, *errors: OktaTokenError) -> None:
        self.errors = list(errors)
        self.fetches = 0

    async def get_token(self) -> str:
        self.fetches += 1
        if self.errors:
            raise self.errors.pop(0)
        return "access-token"

    def invalidate(self, rejected: str | None = None) -> None:
        pass


def make_oauth(fake: Fake, tokens: StubTokens, sleeps: list[float]) -> OktaUsersApiClient:
    client = make(fake, sleeps=sleeps)
    client._token_provider = tokens  # type: ignore[assignment]
    return client


async def test_a_token_outage_is_retried_with_a_back_off() -> None:
    sleeps: list[float] = []
    tokens = StubTokens(OktaTokenError("down", retryable=True, status_code=503))
    client = make_oauth(Fake(ok()), tokens, sleeps)
    assert (await client.get_user(EMAIL))["id"] == "00u1"
    assert tokens.fetches == 2
    assert len(sleeps) == 1


async def test_a_token_rate_limit_honours_retry_after() -> None:
    sleeps: list[float] = []
    limited_reply = httpx.Response(429, headers={"retry-after": "3"})
    tokens = StubTokens(
        OktaTokenError("slow down", retryable=True, status_code=429, response=limited_reply)
    )
    client = make_oauth(Fake(ok()), tokens, sleeps)
    await client.get_user(EMAIL)
    assert sleeps == [3.0]


async def test_a_token_outage_that_never_ends_gives_up_as_unavailable() -> None:
    tokens = StubTokens(*[OktaTokenError("down", retryable=True, status_code=503)] * 10)
    client = make_oauth(Fake(ok()), tokens, [])
    with pytest.raises(OktaUnavailableError):
        await client.get_user(EMAIL)


async def test_refused_credentials_are_reported_as_refused() -> None:
    tokens = StubTokens(
        OktaTokenError("HTTP 401", retryable=False, status_code=401, code="invalid_client")
    )
    client = make_oauth(Fake(ok()), tokens, [])
    with pytest.raises(OktaAuthError, match="refused") as caught:
        await client.get_user(EMAIL)
    assert caught.value.code == "invalid_client"


@pytest.mark.parametrize("why", ["cannot sign the client assertion", "response is malformed"])
async def test_a_local_token_problem_is_not_reported_as_okta_refusing(why: str) -> None:
    tokens = StubTokens(OktaTokenError(why, retryable=False))
    client = make_oauth(Fake(ok()), tokens, [])
    with pytest.raises(OktaAuthError) as caught:
        await client.get_user(EMAIL)
    assert "refused" not in str(caught.value)
    assert why in str(caught.value)
