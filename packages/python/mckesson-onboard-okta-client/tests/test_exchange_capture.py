"""exchange_capture: every httpx call to a chosen host is archived without the caller's help."""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

import httpx
import pytest
from okta_client import (
    OktaUsersApiClient,
    install_exchange_capture,
    parse_host_patterns,
    uninstall_exchange_capture,
)


class Sink:
    def __init__(self) -> None:
        self.records: list[dict[str, Any]] = []

    def submit(self, record: dict[str, Any]) -> None:
        self.records.append(record)


@pytest.fixture
def sink() -> Iterator[Sink]:
    s = Sink()
    yield s
    uninstall_exchange_capture()


def _transport(status: int = 200, body: Any = None) -> httpx.MockTransport:
    return httpx.MockTransport(lambda r: httpx.Response(status, json=body or {"ok": True}))


async def test_any_client_to_a_listed_host_is_archived(sink: Sink) -> None:
    install_exchange_capture(sink, hosts=["*.okta.com", "api.other.test"])
    async with httpx.AsyncClient(transport=_transport()) as http:
        await http.get("https://acme.okta.com/api/v1/users/me")
        await http.get("https://api.other.test/v2/things")  # a new API: only the host was added
        await http.get("https://unrelated.example/x")
    assert [r["request"]["url"] for r in sink.records] == [
        "https://acme.okta.com/api/v1/users/me",
        "https://api.other.test/v2/things",
    ]
    assert sink.records[0]["response"]["status_code"] == 200


async def test_secrets_are_masked_and_form_bodies_not_stored(sink: Sink) -> None:
    install_exchange_capture(sink, hosts=["*.okta.com"])
    async with httpx.AsyncClient(
        transport=_transport(body={"access_token": "t0p", "n": 1})
    ) as http:
        await http.post(
            "https://acme.okta.com/oauth2/v1/token",
            data={"client_assertion": "eyJsecret"},
            headers={"Authorization": "Bearer abc"},
        )
    text = str(sink.records[0])
    assert "eyJsecret" not in text and "t0p" not in text and "Bearer abc" not in text
    assert sink.records[0]["response"]["body"]["n"] == 1


async def test_unreachable_host_is_recorded_and_still_raises(sink: Sink) -> None:
    def boom(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("down")

    install_exchange_capture(sink, hosts=["*.okta.com"])
    async with httpx.AsyncClient(transport=httpx.MockTransport(boom)) as http:
        with pytest.raises(httpx.ConnectError):
            await http.get("https://acme.okta.com/api/v1/users/me")
    assert sink.records[0]["failure"] == "ConnectError"
    assert sink.records[0]["response"] is None


async def test_streamed_response_is_recorded_without_reading_it(sink: Sink) -> None:
    async def chunks() -> Any:
        yield b'{"ok": true}'

    install_exchange_capture(sink, hosts=["*.okta.com"])
    streaming = httpx.MockTransport(lambda r: httpx.Response(200, content=chunks()))
    async with httpx.AsyncClient(transport=streaming) as http:
        request = http.build_request("GET", "https://acme.okta.com/api/v1/logs")
        response = await http.send(request, stream=True)
        assert sink.records[0]["response"]["body"] == "(streamed body not stored)"
        await response.aread()  # the caller can still read it
        await response.aclose()


def test_sync_client_is_covered(sink: Sink) -> None:
    install_exchange_capture(sink, hosts=["*.okta.com"])
    with httpx.Client(transport=_transport()) as http:
        http.get("https://acme.okta.com/api/v1/users/me")
    assert len(sink.records) == 1


async def test_client_with_its_own_sink_is_not_stored_twice(sink: Sink) -> None:
    install_exchange_capture(sink, hosts=["acme.okta.com"])
    own = Sink()
    client = OktaUsersApiClient.from_config(
        org_url="https://acme.okta.com",
        api_token="ssws",
        exchange_sink=own,
        transport=_transport(body={"id": "00u1abcdefghijkl", "profile": {}}),
    )
    await client.get_user("00u1abcdefghijkl")
    await client.aclose()
    assert len(sink.records) == 1
    assert own.records == []  # skipped: the capture hook already stored it


async def test_uninstall_restores_httpx_and_stops_archiving(sink: Sink) -> None:
    original = httpx.AsyncClient.send
    install_exchange_capture(sink, hosts=["*.okta.com"])
    install_exchange_capture(sink, hosts=["*.okta.com"])  # twice: wrapped once
    uninstall_exchange_capture()
    assert httpx.AsyncClient.send is original
    async with httpx.AsyncClient(transport=_transport()) as http:
        await http.get("https://acme.okta.com/x")
    assert sink.records == []


def test_parse_host_patterns() -> None:
    assert parse_host_patterns(" A.com, ,*.B.com ") == ["a.com", "*.b.com"]
    assert parse_host_patterns(None) == []
