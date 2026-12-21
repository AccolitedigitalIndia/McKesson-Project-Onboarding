"""Every refused request is logged with the caller's address (AC: "an attempt is recorded").

A refusal before sign-in has no user to link to, so the address is what the log can say about it.
The address is the Nth entry from the right of `X-Forwarded-For` (N = TRUSTED_PROXY_COUNT, default
1): the entries to its left are whatever the client chose to send. Anything that is not an IP
address is dropped, so a forged header cannot put free text in the log.
"""

from __future__ import annotations

import io

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from mckesson_logging import AccessDenied, CorrelationMiddleware, register_access_denied_handler
from mckesson_logging.client_ip import client_ip, trusted_proxy_count
from starlette.datastructures import Headers

from .conftest import json_lines

PEER = ("203.0.113.7", 50000)


def _headers(**raw: str) -> Headers:
    return Headers({k.replace("_", "-"): v for k, v in raw.items()})


# --- the rule ------------------------------------------------------------------------------


def test_with_no_proxy_header_the_address_is_the_connection_peer() -> None:
    assert client_ip(_headers(), PEER, trusted_proxies=1) == "203.0.113.7"


def test_behind_one_proxy_the_address_is_the_last_entry_the_proxy_wrote() -> None:
    headers = _headers(x_forwarded_for="198.51.100.9, 192.0.2.44")
    assert client_ip(headers, PEER, trusted_proxies=1) == "192.0.2.44"


def test_an_entry_the_client_sent_to_the_left_is_never_taken() -> None:
    headers = _headers(x_forwarded_for="10.9.9.9, 198.51.100.9, 192.0.2.44")
    assert client_ip(headers, PEER, trusted_proxies=1) == "192.0.2.44"


def test_behind_two_proxies_the_address_is_the_second_from_the_right() -> None:
    headers = _headers(x_forwarded_for="198.51.100.9, 192.0.2.44, 192.0.2.45")
    assert client_ip(headers, PEER, trusted_proxies=2) == "192.0.2.44"


@pytest.mark.parametrize(
    ("entry", "expected"),
    [
        ("192.0.2.44:51234", "192.0.2.44"),
        ("[2001:db8::1]:443", "2001:db8::1"),
        ("[2001:db8::1]", "2001:db8::1"),
        ("2001:db8::1", "2001:db8::1"),
    ],
)
def test_a_port_or_brackets_on_the_proxys_entry_are_dropped(entry: str, expected: str) -> None:
    # Azure Application Gateway writes "ip:port"; without this every client fell back to the
    # proxy's own address and shared one rate-limit bucket.
    headers = _headers(x_forwarded_for=f"198.51.100.9, {entry}")
    assert client_ip(headers, PEER, trusted_proxies=1) == expected


def test_an_entry_with_text_after_the_colon_still_falls_back_to_the_peer() -> None:
    headers = _headers(x_forwarded_for="192.0.2.44:evil")
    assert client_ip(headers, PEER, trusted_proxies=1) == "203.0.113.7"


def test_a_header_shorter_than_the_proxy_count_falls_back_to_the_peer() -> None:
    headers = _headers(x_forwarded_for="198.51.100.9")
    assert client_ip(headers, PEER, trusted_proxies=2) == "203.0.113.7"


def test_a_second_header_line_is_the_one_the_proxy_appended() -> None:
    # A client may send X-Forwarded-For itself; the proxy appends to the LAST line. Reading only
    # the first line would log the address the client chose.
    headers = Headers(
        raw=[
            (b"x-forwarded-for", b"6.6.6.6"),  # sent by the client
            (b"x-forwarded-for", b"192.0.2.44"),  # appended by the proxy
        ]
    )
    assert client_ip(headers, PEER, trusted_proxies=1) == "192.0.2.44"


def test_free_text_in_the_header_is_dropped_not_logged() -> None:
    headers = _headers(x_forwarded_for="198.51.100.9, admin\nforged log line")
    assert client_ip(headers, PEER, trusted_proxies=1) == "203.0.113.7"


def test_an_ipv6_address_is_accepted() -> None:
    headers = _headers(x_forwarded_for="2001:db8::1")
    assert client_ip(headers, PEER, trusted_proxies=1) == "2001:db8::1"


def test_nothing_known_gives_none() -> None:
    assert client_ip(_headers(), None, trusted_proxies=1) is None
    assert client_ip(_headers(), ("testclient", 1), trusted_proxies=1) is None


@pytest.mark.parametrize(("env", "expected"), [(None, 1), ("2", 2), ("0", 1), ("-3", 1), ("x", 1)])
def test_the_proxy_count_defaults_to_one_and_is_never_below_one(
    monkeypatch: pytest.MonkeyPatch, env: str | None, expected: int
) -> None:
    # 0 would make "the Nth from the right" the leftmost entry, which the client controls.
    if env is None:
        monkeypatch.delenv("TRUSTED_PROXY_COUNT", raising=False)
    else:
        monkeypatch.setenv("TRUSTED_PROXY_COUNT", env)
    assert trusted_proxy_count() == expected


# --- on the log lines ----------------------------------------------------------------------


@pytest.fixture
def refusing_client(log_output: io.StringIO) -> TestClient:
    app = FastAPI()
    app.add_middleware(CorrelationMiddleware, trusted_proxies=1)
    register_access_denied_handler(app)

    @app.get("/denied")
    async def denied() -> None:
        raise AccessDenied(reason="not_staff")

    return TestClient(app, raise_server_exceptions=False, client=PEER)


def test_a_refusal_line_carries_the_callers_address(
    refusing_client: TestClient, log_output: io.StringIO
) -> None:
    refusing_client.get("/denied")
    refused = [e for e in json_lines(log_output) if e["event"] == "access_denied"]
    assert len(refused) == 1
    assert refused[0]["client_ip"] == "203.0.113.7"


def test_the_address_behind_a_proxy_is_the_one_the_proxy_wrote(
    refusing_client: TestClient, log_output: io.StringIO
) -> None:
    refusing_client.get("/denied", headers={"X-Forwarded-For": "10.9.9.9, 192.0.2.44"})
    refused = [e for e in json_lines(log_output) if e["event"] == "access_denied"]
    assert refused[0]["client_ip"] == "192.0.2.44"


def test_a_request_with_no_known_address_has_no_client_ip_field(
    make_app, log_output: io.StringIO
) -> None:  # type: ignore[no-untyped-def]
    app = make_app()

    @app.get("/ok")
    async def ok() -> dict[str, str]:
        return {"status": "ok"}

    TestClient(app).get("/ok")  # the test client's peer is the name "testclient", not an address
    completed = [e for e in json_lines(log_output) if e["event"] == "request_completed"]
    assert completed
    assert "client_ip" not in completed[0]
