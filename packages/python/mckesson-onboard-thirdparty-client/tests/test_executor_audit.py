"""Executor behaviour added after review: attempt history in the archive, a total time budget for
retries, and repeated response headers kept."""

from __future__ import annotations

import json
from dataclasses import replace

import httpx
import pytest
from thirdparty_client.errors import ThirdPartyUnavailable
from thirdparty_client.services import SERVICES, RetryPolicy, ServiceConfig, ThirdPartyService

from .test_executor import LOOKUP, SAMPLE_BODY, Rig, ok


async def test_the_archive_record_lists_the_attempts_that_were_retried() -> None:
    replies = iter(
        [
            httpx.Response(503, content=b"busy"),
            httpx.Response(429, headers={"Retry-After": "1"}),
            httpx.Response(200, content=SAMPLE_BODY),
        ]
    )
    rig = Rig(lambda _r: next(replies))

    await rig.executor.execute(LOOKUP, {"npi": "1467949560"})

    [record] = rig.sink.records
    assert record["attempt_log"] == [
        {"attempt": 1, "status_code": 503},
        {"attempt": 2, "status_code": 429},
    ]


async def test_a_retried_transport_error_is_listed_by_class_only() -> None:
    calls = {"n": 0}

    def flaky(request: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        if calls["n"] == 1:
            raise httpx.ConnectError("secret-host.example refused", request=request)
        return httpx.Response(200, content=SAMPLE_BODY)

    rig = Rig(flaky)
    await rig.executor.execute(LOOKUP, {"npi": "1467949560"})

    [record] = rig.sink.records
    assert record["attempt_log"] == [{"attempt": 1, "error": "ConnectError"}]
    assert "secret-host" not in json.dumps(record)


async def test_a_failed_call_also_lists_its_retried_attempts() -> None:
    def refuse(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused", request=request)

    rig = Rig(refuse)
    with pytest.raises(ThirdPartyUnavailable):
        await rig.executor.execute(LOOKUP, {"npi": "1467949560"})

    assert rig.sink.records[0]["attempt_log"] == [
        {"attempt": 1, "error": "ConnectError"},
        {"attempt": 2, "error": "ConnectError"},
    ]


async def test_a_call_that_needed_no_retry_has_no_attempt_log() -> None:
    rig = Rig(ok)
    await rig.executor.execute(LOOKUP, {"npi": "1467949560"})
    assert "attempt_log" not in rig.sink.records[0]


def _budgeted(budget_s: float) -> dict[ThirdPartyService, ServiceConfig]:
    config = SERVICES[LOOKUP]
    return {LOOKUP: replace(config, retry=RetryPolicy(max_attempts=5, total_budget_s=budget_s))}


async def test_a_retry_that_would_pass_the_time_budget_is_not_made() -> None:
    rig = Rig(
        lambda _r: httpx.Response(503, headers={"Retry-After": "10"}, content=b"busy"),
        services=_budgeted(5.0),
    )

    result = await rig.executor.execute(LOOKUP, {"npi": "1467949560"})

    assert (result.status_code, result.attempts) == (503, 1)  # waiting 10 s would pass 5 s
    assert rig.sleeps == []


async def test_a_transport_error_past_the_time_budget_raises_without_retrying() -> None:
    def refuse(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused", request=request)

    rig = Rig(refuse, services=_budgeted(0.1))  # the first back-off (0.5 s) is already too long

    with pytest.raises(ThirdPartyUnavailable) as caught:
        await rig.executor.execute(LOOKUP, {"npi": "1467949560"})

    assert caught.value.attempts == 1
    assert rig.sleeps == []


def test_a_policy_with_no_budget_is_refused() -> None:
    with pytest.raises(ValueError, match="total_budget_s"):
        replace(SERVICES[LOOKUP], retry=RetryPolicy(total_budget_s=0))


async def test_repeated_response_headers_are_kept_joined() -> None:
    rig = Rig(
        lambda _r: httpx.Response(
            200,
            content=SAMPLE_BODY,
            headers=[("Link", "<a>; rel=next"), ("Link", "<b>; rel=prev"), ("X-One", "1")],
        )
    )

    result = await rig.executor.execute(LOOKUP, {"npi": "1467949560"})

    assert result.headers["link"] == "<a>; rel=next, <b>; rel=prev"
    assert result.headers["x-one"] == "1"
    assert rig.sink.records[0]["response"]["headers"]["link"] == "<a>; rel=next, <b>; rel=prev"
