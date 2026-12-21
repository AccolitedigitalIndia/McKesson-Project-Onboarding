"""``client_ip``: where a request came from, on every log line of that request (MPL-1183)."""

from __future__ import annotations

import io

import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient
from mckesson_logging import ENVELOPE_FIELDS, CorrelationMiddleware, register_access_denied_handler
from mckesson_logging.middleware import client_ip
from starlette.datastructures import Headers

from .conftest import json_lines


def _app() -> FastAPI:
    app = FastAPI()
    app.add_middleware(CorrelationMiddleware)  # reads TRUSTED_PROXY_COUNT when it is built
    register_access_denied_handler(app)

    @app.get("/ok")
    async def ok() -> dict[str, str]:
        return {"ok": "1"}

    @app.get("/denied")
    async def denied() -> None:
        raise HTTPException(status_code=403, detail="nope")

    @app.get("/boom")
    async def boom() -> None:
        raise RuntimeError("x")

    return app


def _lines(log_output: io.StringIO, event: str) -> list[dict[str, object]]:
    return [e for e in json_lines(log_output) if e.get("event") == event]


def _scope(peer: tuple[str, int] | None) -> dict[str, object]:
    return {"client": peer}


# --- the rule ---


def test_the_peer_address_is_used_when_there_is_no_forwarded_header() -> None:
    assert client_ip(Headers({}), _scope(("203.0.113.9", 5555))) == "203.0.113.9"  # type: ignore[arg-type]


def test_the_entry_the_trusted_proxy_appended_is_used_not_the_one_the_client_sent() -> None:
    headers = Headers({"x-forwarded-for": "6.6.6.6, 198.51.100.7"})  # 6.6.6.6 is client-chosen
    assert client_ip(headers, _scope(("10.0.0.1", 1))) == "198.51.100.7"  # type: ignore[arg-type]


def test_with_two_trusted_proxies_the_second_entry_from_the_right_is_used() -> None:
    headers = Headers({"x-forwarded-for": "6.6.6.6, 198.51.100.7, 10.1.1.1"})
    assert client_ip(headers, _scope(("10.0.0.1", 1)), 2) == "198.51.100.7"  # type: ignore[arg-type]


def test_a_header_shorter_than_the_proxy_count_falls_back_to_the_peer() -> None:
    headers = Headers({"x-forwarded-for": "198.51.100.7"})
    assert client_ip(headers, _scope(("203.0.113.9", 1)), 2) == "203.0.113.9"  # type: ignore[arg-type]


@pytest.mark.parametrize(
    ("entry", "expected"),
    [
        ("198.51.100.7:4711", "198.51.100.7"),  # a proxy that appends the source port
        ("[2001:db8::1]:443", "2001:db8::1"),
        ("2001:DB8:0:0:0:0:0:1", "2001:db8::1"),  # written in the canonical form
        ("  198.51.100.7  ", "198.51.100.7"),
    ],
)
def test_the_forms_proxies_write_are_understood(entry: str, expected: str) -> None:
    headers = Headers({"x-forwarded-for": entry})
    assert client_ip(headers, _scope(None)) == expected  # type: ignore[arg-type]


@pytest.mark.parametrize(
    "entry", ["not-an-ip", "<script>", "1.2.3", "999.1.1.1", "a, b", "1.2.3.4.5"]
)
def test_an_entry_that_is_not_an_address_is_refused_and_the_peer_is_used(entry: str) -> None:
    headers = Headers({"x-forwarded-for": entry})
    assert client_ip(headers, _scope(("203.0.113.9", 1))) == "203.0.113.9"  # type: ignore[arg-type]


def test_no_address_at_all_gives_none() -> None:
    assert client_ip(Headers({}), _scope(None)) is None  # type: ignore[arg-type]
    assert client_ip(Headers({}), _scope(("testclient", 50000))) is None  # type: ignore[arg-type]


# --- on the log lines ---


def test_request_completed_carries_the_client_ip_in_the_envelope(log_output: io.StringIO) -> None:
    TestClient(_app(), client=("203.0.113.9", 5555)).get("/ok")
    [done] = _lines(log_output, "request_completed")
    assert done["client_ip"] == "203.0.113.9"
    assert set(done) <= ENVELOPE_FIELDS  # a top-level field, not under attributes


def test_a_denial_and_an_unhandled_error_carry_it_too(log_output: io.StringIO) -> None:
    client = TestClient(_app(), client=("203.0.113.9", 5555), raise_server_exceptions=False)
    client.get("/denied")
    client.get("/boom")
    [denied] = _lines(log_output, "access_denied")
    [crashed] = _lines(log_output, "unhandled_exception")
    assert denied["client_ip"] == crashed["client_ip"] == "203.0.113.9"


def test_the_forwarded_header_is_what_gets_logged_behind_the_proxy(log_output: io.StringIO) -> None:
    TestClient(_app(), client=("10.0.0.1", 1)).get(
        "/ok", headers={"x-forwarded-for": "6.6.6.6, 198.51.100.7"}
    )
    [done] = _lines(log_output, "request_completed")
    assert done["client_ip"] == "198.51.100.7"


def test_two_trusted_proxies_are_honoured_from_the_environment(
    log_output: io.StringIO, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("TRUSTED_PROXY_COUNT", "2")
    TestClient(_app(), client=("10.0.0.1", 1)).get(
        "/ok", headers={"x-forwarded-for": "6.6.6.6, 198.51.100.7, 10.1.1.1"}
    )
    [done] = _lines(log_output, "request_completed")
    assert done["client_ip"] == "198.51.100.7"


@pytest.mark.parametrize("value", ["0", "-3", "abc", ""])
def test_a_bad_proxy_count_means_one_never_the_client_chosen_first_entry(
    log_output: io.StringIO, monkeypatch: pytest.MonkeyPatch, value: str
) -> None:
    monkeypatch.setenv("TRUSTED_PROXY_COUNT", value)
    TestClient(_app(), client=("10.0.0.1", 1)).get(
        "/ok", headers={"x-forwarded-for": "6.6.6.6, 198.51.100.7"}
    )
    [done] = _lines(log_output, "request_completed")
    assert done["client_ip"] == "198.51.100.7"


def test_garbage_in_the_header_never_reaches_the_log(log_output: io.StringIO) -> None:
    TestClient(_app(), client=("203.0.113.9", 5555)).get(
        "/ok", headers={"x-forwarded-for": 'evil"}{"event":"forged"'}
    )
    [done] = _lines(log_output, "request_completed")
    assert done["client_ip"] == "203.0.113.9"
    assert "evil" not in log_output.getvalue() and "forged" not in log_output.getvalue()


def test_an_ipv6_address_passes_the_masking_unchanged(log_output: io.StringIO) -> None:
    TestClient(_app(), client=("2001:db8::1234:5678", 5555)).get("/ok")
    [done] = _lines(log_output, "request_completed")
    assert done["client_ip"] == "2001:db8::1234:5678"


def test_a_request_with_no_usable_address_has_no_field(log_output: io.StringIO) -> None:
    TestClient(_app()).get("/ok")  # the test client's peer is the host name "testclient"
    [done] = _lines(log_output, "request_completed")
    assert "client_ip" not in done
