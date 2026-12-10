from __future__ import annotations

import base64
import json
import uuid
from collections.abc import Callable
from dataclasses import replace
from typing import Any

import httpx
import pytest
from pydantic import BaseModel
from structlog.testing import capture_logs
from thirdparty_client.errors import (
    ContextError,
    ThirdPartyConfigError,
    ThirdPartyResponseTooLarge,
    ThirdPartyUnavailable,
)
from thirdparty_client.executor import ThirdPartyExecutor, ThirdPartyResult
from thirdparty_client.services import SERVICES, AuthType, ServiceConfig, ThirdPartyService
from thirdparty_client.sinks import MemorySink

LOOKUP = ThirdPartyService.NPI_LOOKUP
SEARCH = ThirdPartyService.NPI_SEARCH

# The registry's answer for 1467949560, trimmed to what the tests look at.
SAMPLE_BODY = json.dumps(
    {
        "result_count": 1,
        "results": [
            {
                "basic": {"first_name": "SHEKIERA", "last_name": "ALLEN", "status": "A"},
                "number": "1467949560",
                "enumeration_type": "NPI-1",
                "addresses": [{"address_1": "3100 EUCLID AVE", "city": "CLEVELAND", "state": "OH"}],
            }
        ],
    }
).encode()

Handler = Callable[[httpx.Request], httpx.Response]


class Rig:
    def __init__(self, handler: Handler, **executor_args: Any) -> None:
        self.requests: list[httpx.Request] = []
        self.sleeps: list[float] = []
        self.sink = MemorySink()

        def recording(request: httpx.Request) -> httpx.Response:
            self.requests.append(request)
            return handler(request)

        async def sleep(seconds: float) -> None:
            self.sleeps.append(seconds)

        self.client = httpx.AsyncClient(transport=httpx.MockTransport(recording))
        self.executor = ThirdPartyExecutor(
            sink=executor_args.pop("sink", self.sink),
            client=self.client,
            sleep=sleep,
            jitter=lambda: 1.0,
            **executor_args,
        )


def ok(_request: httpx.Request) -> httpx.Response:
    return httpx.Response(200, content=SAMPLE_BODY, headers={"content-type": "application/json"})


async def test_lookup_builds_the_expected_request() -> None:
    rig = Rig(ok)

    result = await rig.executor.execute(LOOKUP, {"npi": "1467949560"})

    [request] = rig.requests
    assert request.method == "GET"
    assert (request.url.scheme, request.url.host, request.url.path) == (
        "https",
        "npiregistry.cms.hhs.gov",
        "/api/",
    )
    assert dict(request.url.params) == {"version": "2.1", "number": "1467949560"}
    assert "authorization" not in request.headers
    assert request.headers["user-agent"].startswith("onboard-thirdparty-client/")
    assert isinstance(result, ThirdPartyResult)
    assert result.status_code == 200
    assert result.attempts == 1
    assert uuid.UUID(result.response_id).version == 4


async def test_the_sample_response_is_returned_raw_and_unparsed() -> None:
    result = await Rig(ok).executor.execute(LOOKUP, {"npi": "1467949560"})
    assert result.body == SAMPLE_BODY
    assert isinstance(result.body, bytes)
    assert result.headers["content-type"] == "application/json"


async def test_search_maps_the_sample_query_and_leaves_absent_fields_out() -> None:
    rig = Rig(ok)

    await rig.executor.execute(
        SEARCH, {"last_name": "Smith", "state": "OH", "enumeration_type": "NPI-1", "limit": 3}
    )

    assert dict(rig.requests[0].url.params) == {
        "version": "2.1",
        "last_name": "Smith",
        "state": "OH",
        "enumeration_type": "NPI-1",
        "limit": "3",
        "skip": "0",
    }


async def test_search_values_are_percent_encoded() -> None:
    rig = Rig(ok)
    await rig.executor.execute(SEARCH, {"organization_name": "Patel & Sons / Eye Care"})
    url = rig.requests[0].url
    assert "%26" in str(url)  # the ampersand cannot start a new parameter
    assert url.params["organization_name"] == "Patel & Sons / Eye Care"
    assert set(url.params) == {"version", "organization_name", "limit", "skip"}


async def test_an_invalid_context_sends_nothing_and_archives_nothing() -> None:
    rig = Rig(ok)

    with pytest.raises(ContextError) as caught:
        await rig.executor.execute(LOOKUP, {"npi": "1234567890"})  # check digit is wrong

    assert caught.value.errors[0]["field"] == "npi"
    assert rig.requests == []
    assert rig.sink.records == []


async def test_an_unknown_service_is_a_config_error() -> None:
    rig = Rig(ok, services={})
    with pytest.raises(ThirdPartyConfigError, match="npi_lookup"):
        await rig.executor.execute(LOOKUP, {"npi": "1467949560"})
    assert rig.requests == []


async def test_a_200_with_an_errors_body_is_returned_not_raised() -> None:
    body = b'{"Errors":[{"description":"Invalid NPI","field":"number","number":"07"}]}'
    rig = Rig(lambda _r: httpx.Response(200, content=body))

    result = await rig.executor.execute(LOOKUP, {"npi": "1467949560"})

    assert (result.status_code, result.body) == (200, body)
    assert rig.sink.records[0]["response"]["body"]["Errors"][0]["field"] == "number"


async def test_a_4xx_is_returned_archived_and_not_retried() -> None:
    rig = Rig(lambda _r: httpx.Response(404, content=b"nope"))

    result = await rig.executor.execute(LOOKUP, {"npi": "1467949560"})

    assert (result.status_code, result.attempts) == (404, 1)
    assert len(rig.requests) == 1
    assert rig.sleeps == []
    assert rig.sink.records[0]["response"]["status_code"] == 404


async def test_a_503_then_a_200_is_retried_once() -> None:
    replies = iter([httpx.Response(503), httpx.Response(200, content=SAMPLE_BODY)])
    rig = Rig(lambda _r: next(replies))

    result = await rig.executor.execute(LOOKUP, {"npi": "1467949560"})

    assert (result.status_code, result.attempts) == (200, 2)
    assert rig.sleeps == [0.5]
    assert len(rig.sink.records) == 1  # one record per call, not per attempt
    assert rig.sink.records[0]["attempts"] == 2


async def test_a_429_retry_after_is_honoured() -> None:
    replies = iter(
        [httpx.Response(429, headers={"Retry-After": "7"}), httpx.Response(200, content=b"{}")]
    )
    rig = Rig(lambda _r: next(replies))

    await rig.executor.execute(LOOKUP, {"npi": "1467949560"})

    assert rig.sleeps == [7.0]


async def test_after_the_last_attempt_the_status_is_returned() -> None:
    rig = Rig(lambda _r: httpx.Response(503, content=b"busy"))

    result = await rig.executor.execute(LOOKUP, {"npi": "1467949560"})

    assert (result.status_code, result.attempts) == (503, 3)
    assert rig.sleeps == [0.5, 1.0]
    assert rig.sink.records[0]["response"]["status_code"] == 503


async def test_a_transport_error_is_retried_then_raised_and_archived() -> None:
    def refuse(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused", request=request)

    rig = Rig(refuse)

    with pytest.raises(ThirdPartyUnavailable) as caught:
        await rig.executor.execute(LOOKUP, {"npi": "1467949560"})

    assert caught.value.attempts == 3
    assert caught.value.error == "ConnectError"
    assert len(rig.requests) == 3
    [record] = rig.sink.records
    assert record["failure"] == "ConnectError"
    assert record["response"] is None
    assert record["response_id"] == caught.value.response_id


async def test_a_transport_error_then_a_success_recovers() -> None:
    calls = {"n": 0}

    def flaky(request: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        if calls["n"] == 1:
            raise httpx.ReadTimeout("slow", request=request)
        return httpx.Response(200, content=SAMPLE_BODY)

    result = await Rig(flaky).executor.execute(LOOKUP, {"npi": "1467949560"})

    assert (result.status_code, result.attempts) == (200, 2)


async def test_a_body_over_the_cap_raises_and_is_archived_without_the_body() -> None:
    small = replace(SERVICES[LOOKUP], max_body_bytes=10)
    rig = Rig(ok, services={LOOKUP: small})

    with pytest.raises(ThirdPartyResponseTooLarge) as caught:
        await rig.executor.execute(LOOKUP, {"npi": "1467949560"})

    assert caught.value.limit == 10
    [record] = rig.sink.records
    assert record["failure"] == "ThirdPartyResponseTooLarge"
    assert record["response"]["status_code"] == 200
    assert record["response"]["body"] is None


async def test_a_body_without_a_content_length_is_still_capped_while_streaming() -> None:
    small = replace(SERVICES[LOOKUP], max_body_bytes=10)

    async def chunks() -> Any:
        for _ in range(5):
            yield b"0123456789"

    rig = Rig(lambda _r: httpx.Response(200, content=chunks()), services={LOOKUP: small})

    with pytest.raises(ThirdPartyResponseTooLarge):
        await rig.executor.execute(LOOKUP, {"npi": "1467949560"})


async def test_a_redirect_is_returned_not_followed() -> None:
    rig = Rig(lambda _r: httpx.Response(302, headers={"Location": "https://evil.test/"}))

    result = await rig.executor.execute(LOOKUP, {"npi": "1467949560"})

    assert result.status_code == 302
    assert len(rig.requests) == 1


async def test_the_archive_record_carries_the_response_id_and_the_service() -> None:
    rig = Rig(ok)

    result = await rig.executor.execute(LOOKUP, {"npi": "1467949560"})

    [record] = rig.sink.records
    assert record["response_id"] == result.response_id
    assert record["third_party_service"] == "npi_lookup"
    assert record["request"]["url"].endswith("/api/?version=2.1&number=1467949560")
    assert record["response"]["body"]["results"][0]["basic"]["first_name"] == "SHEKIERA"


async def test_a_service_with_archiving_off_stores_nothing_but_still_returns_an_id() -> None:
    quiet = replace(SERVICES[LOOKUP], archive=False)
    rig = Rig(ok, services={LOOKUP: quiet})

    result = await rig.executor.execute(LOOKUP, {"npi": "1467949560"})

    assert rig.sink.records == []
    assert uuid.UUID(result.response_id)


async def test_no_sink_at_all_is_fine() -> None:
    rig = Rig(ok, sink=None)
    result = await rig.executor.execute(LOOKUP, {"npi": "1467949560"})
    assert result.status_code == 200


class _BrokenSink:
    def submit(self, record: dict[str, Any]) -> None:
        raise RuntimeError("storage down")


async def test_a_sink_that_raises_does_not_break_the_call() -> None:
    rig = Rig(ok, sink=_BrokenSink())

    result = await rig.executor.execute(LOOKUP, {"npi": "1467949560"})

    assert result.status_code == 200


async def test_a_binary_body_is_returned_and_archived_as_base64() -> None:
    rig = Rig(lambda _r: httpx.Response(200, content=b"\xff\xfe\x00\x01"))

    result = await rig.executor.execute(LOOKUP, {"npi": "1467949560"})

    assert result.body == b"\xff\xfe\x00\x01"
    stored = rig.sink.records[0]["response"]
    assert stored["body_encoding"] == "base64"
    assert base64.b64decode(stored["body"]) == b"\xff\xfe\x00\x01"


async def test_logs_never_contain_the_npi_the_body_or_the_names() -> None:
    rig = Rig(ok)

    with capture_logs() as logs:
        await rig.executor.execute(LOOKUP, {"npi": "1467949560"})

    text = json.dumps(logs, default=str)
    assert "1467949560" not in text
    assert "SHEKIERA" not in text
    assert "EUCLID" not in text
    [completed] = [entry for entry in logs if entry["event"] == "thirdparty_call_completed"]
    assert completed["service"] == "npi_lookup"
    assert completed["status_code"] == 200
    assert "duration_ms" in completed and "response_id" in completed


async def test_retries_and_failures_are_logged_without_values() -> None:
    def refuse(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused for 1467949560", request=request)

    rig = Rig(refuse)
    with capture_logs() as logs, pytest.raises(ThirdPartyUnavailable):
        await rig.executor.execute(LOOKUP, {"npi": "1467949560"})

    events = [entry["event"] for entry in logs]
    assert events.count("thirdparty_call_retried") == 2
    assert events.count("thirdparty_call_failed") == 1
    assert "1467949560" not in json.dumps(logs, default=str)


class _Ctx(BaseModel):
    pass


async def test_an_api_key_service_sends_the_key_and_the_archive_masks_it() -> None:
    config = ServiceConfig(
        name="vendor",
        base_url="https://vendor.test",
        path="/v1",
        method="GET",
        auth=AuthType.API_KEY,
        context_model=_Ctx,
        query_map={},
        credentials_ref="vendor-key",
    )

    class Secrets:
        def get(self, ref: str) -> dict[str, str]:
            return {"api_key": "super-secret-key"}

    rig = Rig(ok, services={LOOKUP: config}, secrets=Secrets())

    await rig.executor.execute(LOOKUP, {})

    assert rig.requests[0].headers["x-api-key"] == "super-secret-key"
    assert rig.sink.records[0]["request"]["headers"]["x-api-key"] == "***"
    assert "super-secret-key" not in json.dumps(rig.sink.records, default=str)


async def test_aclose_closes_a_client_the_executor_made_and_not_one_it_was_given() -> None:
    owned = ThirdPartyExecutor()
    await owned.aclose()
    assert owned._client.is_closed  # noqa: SLF001

    rig = Rig(ok)
    await rig.executor.aclose()
    assert not rig.client.is_closed
    await rig.client.aclose()
