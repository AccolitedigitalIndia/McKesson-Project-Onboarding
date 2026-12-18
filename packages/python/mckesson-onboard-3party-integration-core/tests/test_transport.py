"""The transport against a fake vendor: retries, what is safe to repeat, errors, records."""

from __future__ import annotations

import asyncio
import random
from collections.abc import Awaitable, Callable, Iterator
from typing import Any

import httpx
import pytest
import structlog

from integration_core import (
    AuditConfig,
    AuthError,
    ExchangeRecord,
    HttpTransport,
    OutcomeUnknownError,
    PermanentError,
    RetryableError,
    RetryPolicy,
    Timeouts,
    UnexpectedResponseError,
    check_status,
)

URL = "https://vendor.example/api/"
POLICY = RetryPolicy(max_retries=2, base_delay=0.5, max_delay=4.0, max_total_wait=5.0, jitter=False)

Handler = Callable[[httpx.Request], httpx.Response | Awaitable[httpx.Response]]


class Sink:
    def __init__(self, *, fail: bool = False) -> None:
        self.records: list[ExchangeRecord] = []
        self.fail = fail

    async def record(self, record: ExchangeRecord) -> None:
        if self.fail:
            raise RuntimeError("the database is down")
        self.records.append(record)


class Fixture:
    def __init__(self, handler: Handler, sink: Sink | None = None, **kwargs: Any) -> None:
        self.calls: list[httpx.Request] = []
        self.sleeps: list[float] = []

        async def respond(request: httpx.Request) -> httpx.Response:
            self.calls.append(request)
            result = handler(request)
            if isinstance(result, httpx.Response):
                return result
            return await result

        async def sleep(seconds: float) -> None:
            self.sleeps.append(seconds)

        self.http = httpx.AsyncClient(transport=httpx.MockTransport(respond))
        self.transport = HttpTransport(
            self.http,
            adapter="npi",
            retry=kwargs.pop("retry", POLICY),
            sink=sink,
            audit=kwargs.pop(
                "audit", AuditConfig(enabled=True, account_url="https://a.blob.core.windows.net")
            ),
            store_bodies=kwargs.pop("store_bodies", True),
            sleep=sleep,
            rng=random.Random(1),
            clock=lambda: 1_000_000.0,
            **kwargs,
        )

    async def get(self, *, idempotent: bool = True, **kwargs: Any) -> httpx.Response:
        return await self.transport.request(
            "GET", URL, operation="npi.lookup", idempotent=idempotent, **kwargs
        )


def sequence(*items: httpx.Response | Exception) -> Handler:
    """Answer the calls in turn; an exception is raised, the last item repeats."""
    queue = list(items)

    def handler(request: httpx.Request) -> httpx.Response:
        item = queue.pop(0) if len(queue) > 1 else queue[0]
        if isinstance(item, Exception):
            raise item
        return item

    return handler


@pytest.fixture(autouse=True)
def _clean_context() -> Iterator[None]:
    structlog.contextvars.clear_contextvars()
    yield
    structlog.contextvars.clear_contextvars()


async def test_a_good_answer_is_returned_and_recorded_once() -> None:
    sink = Sink()
    fx = Fixture(sequence(httpx.Response(200, json={"ok": True})), sink)
    response = await fx.get(params={"number": "1467949560"})
    assert response.status_code == 200 and response.json() == {"ok": True}
    assert len(fx.calls) == 1 and fx.sleeps == []
    assert [r.attempt for r in sink.records] == [1]
    assert sink.records[0].status_code == 200 and sink.records[0].operation == "npi.lookup"


async def test_a_503_is_retried_and_each_attempt_is_recorded() -> None:
    sink = Sink()
    fx = Fixture(sequence(httpx.Response(503), httpx.Response(200)), sink)
    response = await fx.get()
    assert response.status_code == 200
    assert fx.sleeps == [0.5]
    assert [(r.attempt, r.status_code) for r in sink.records] == [(1, 503), (2, 200)]


async def test_retries_run_out_as_a_retryable_error() -> None:
    fx = Fixture(sequence(httpx.Response(503)))
    with pytest.raises(RetryableError) as caught:
        await fx.get()
    assert caught.value.code == "http_503" and caught.value.status_code == 503
    assert len(fx.calls) == 3 and fx.sleeps == [0.5, 1.0]


async def test_a_5xx_on_a_call_that_must_not_repeat_is_an_unknown_outcome() -> None:
    fx = Fixture(sequence(httpx.Response(503)))
    with pytest.raises(OutcomeUnknownError):
        await fx.get(idempotent=False)
    assert len(fx.calls) == 1 and fx.sleeps == []


async def test_a_429_is_retried_even_when_the_call_must_not_repeat() -> None:
    fx = Fixture(sequence(httpx.Response(429, headers={"retry-after": "2"}), httpx.Response(200)))
    response = await fx.get(idempotent=False)
    assert response.status_code == 200 and fx.sleeps == [2.0]


async def test_a_wait_over_the_budget_is_not_started() -> None:
    fx = Fixture(sequence(httpx.Response(429, headers={"retry-after": "60"})))
    with pytest.raises(RetryableError) as caught:
        await fx.get()
    assert caught.value.retry_after == 60.0
    assert fx.sleeps == [] and len(fx.calls) == 1


async def test_a_refused_connection_is_repeated_even_when_the_call_must_not_repeat() -> None:
    fx = Fixture(sequence(httpx.ConnectError("refused"), httpx.Response(200)))
    response = await fx.get(idempotent=False)
    assert response.status_code == 200 and len(fx.calls) == 2


async def test_a_lost_answer_on_a_call_that_must_not_repeat_is_an_unknown_outcome() -> None:
    fx = Fixture(sequence(httpx.ReadTimeout("slow")))
    with pytest.raises(OutcomeUnknownError):
        await fx.get(idempotent=False)
    assert len(fx.calls) == 1


async def test_a_lost_answer_on_a_read_is_repeated() -> None:
    fx = Fixture(sequence(httpx.ReadTimeout("slow"), httpx.Response(200)))
    response = await fx.get()
    assert response.status_code == 200 and len(fx.calls) == 2


async def test_a_vendor_that_never_answers_hits_the_total_timeout() -> None:
    async def slow(request: httpx.Request) -> httpx.Response:
        await asyncio.sleep(5)
        return httpx.Response(200)

    sink = Sink()
    fx = Fixture(slow, sink, timeouts=Timeouts(connect=1, response=1, total=0.05))
    with pytest.raises(OutcomeUnknownError):
        await fx.get(idempotent=False)
    assert sink.records[0].status_code is None and sink.records[0].error == "TimeoutError"


@pytest.mark.parametrize("status", [401, 403])
async def test_refused_credentials_are_an_auth_error_and_not_repeated(status: int) -> None:
    fx = Fixture(sequence(httpx.Response(status)))
    with pytest.raises(AuthError) as caught:
        await fx.get()
    assert caught.value.status_code == status and len(fx.calls) == 1


async def test_any_other_status_is_returned_for_the_connector_to_read() -> None:
    fx = Fixture(sequence(httpx.Response(404)))
    assert (await fx.get()).status_code == 404 and len(fx.calls) == 1


async def test_the_idempotency_key_is_sent_when_both_parts_are_given() -> None:
    fx = Fixture(sequence(httpx.Response(200)))
    await fx.get(idempotency_key="abc", idempotency_header="Idempotency-Key")
    assert fx.calls[0].headers["idempotency-key"] == "abc"


async def test_the_idempotency_key_is_not_sent_without_a_header_name() -> None:
    fx = Fixture(sequence(httpx.Response(200)))
    await fx.get(idempotency_key="abc")
    assert "idempotency-key" not in fx.calls[0].headers


async def test_the_correlation_id_is_forwarded_and_recorded() -> None:
    structlog.contextvars.bind_contextvars(request_id="req-1")
    sink = Sink()
    fx = Fixture(sequence(httpx.Response(200)), sink)
    await fx.get()
    assert fx.calls[0].headers["x-request-id"] == "req-1"
    assert sink.records[0].request_id == "req-1"


async def test_secrets_never_reach_the_sink() -> None:
    sink = Sink()
    fx = Fixture(sequence(httpx.Response(200)), sink)
    await fx.get(
        headers={"Authorization": "Bearer top-secret"},
        params={"number": "1467949560", "api_key": "s3cret"},
    )
    record = sink.records[0]
    assert record.request_headers["authorization"] == "***"
    assert "s3cret" not in record.url and "number=1467949560" in record.url
    assert "top-secret" not in repr(record)


async def test_a_failing_sink_does_not_fail_the_call() -> None:
    fx = Fixture(sequence(httpx.Response(200)), Sink(fail=True))
    assert (await fx.get()).status_code == 200


async def test_a_json_body_is_recorded() -> None:
    sink = Sink()
    fx = Fixture(sequence(httpx.Response(200, json={"id": "done"})), sink)
    await fx.transport.request(
        "POST", URL, operation="x.create", idempotent=False, json={"name": "a"}
    )
    assert "name" in (sink.records[0].request_body or "")
    assert sink.records[0].response_body == '{"id":"done"}'


async def test_bodies_are_not_archived_unless_the_adapter_allows_it() -> None:
    sink = Sink()
    fx = Fixture(sequence(httpx.Response(200, json={"id": "done"})), sink, store_bodies=False)
    await fx.transport.request(
        "POST", URL, operation="x.create", idempotent=False, json={"name": "a"}
    )
    record = sink.records[0]
    assert record.request_body is None and record.response_body is None
    assert record.status_code == 200  # the metadata is still kept


async def test_a_new_transport_does_not_archive_bodies_by_default() -> None:
    sink = Sink()
    http = httpx.AsyncClient(transport=httpx.MockTransport(lambda r: httpx.Response(200, json={})))
    transport = HttpTransport(
        http,
        adapter="new",
        sink=sink,
        audit=AuditConfig(enabled=True, account_url="https://a.blob.core.windows.net"),
    )
    await transport.request("GET", URL, operation="new.read", idempotent=True)
    assert sink.records[0].response_body is None


def test_check_status() -> None:
    ok = httpx.Response(200)
    assert check_status(ok, adapter="npi", operation="npi.lookup") is ok
    with pytest.raises(PermanentError) as caught:
        check_status(httpx.Response(400), adapter="npi", operation="npi.lookup")
    assert caught.value.code == "http_400"
    assert check_status(httpx.Response(404), adapter="npi", operation="o", accept={200, 404})


def test_timeouts_must_be_positive() -> None:
    with pytest.raises(ValueError):
        Timeouts(connect=0)


async def test_an_answer_that_cannot_be_read_is_not_a_request_that_never_left() -> None:
    fx = Fixture(sequence(httpx.DecodingError("bad gzip")))
    with pytest.raises(UnexpectedResponseError) as caught:
        await fx.get()
    assert caught.value.code == "DecodingError"
    assert len(fx.calls) == 1 and fx.sleeps == []  # not repeated


async def test_an_unreadable_answer_to_a_write_is_an_unknown_outcome() -> None:
    fx = Fixture(sequence(httpx.TooManyRedirects("loop")))
    with pytest.raises(OutcomeUnknownError):
        await fx.get(idempotent=False)
    assert len(fx.calls) == 1
