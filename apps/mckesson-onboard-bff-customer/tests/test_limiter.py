"""Unit tests for the rate-limiter key function.

Exercises _client_ip directly against synthetic Starlette Request objects
and monkeypatches _proxy_count to cover each TRUSTED_PROXY_COUNT variant.
"""

from __future__ import annotations

import pytest
from app import limiter as limiter_module
from app.limiter import _client_ip
from starlette.requests import Request


def _request_with(xff: str | None, client_host: str | None = "10.0.0.1") -> Request:
    headers: list[tuple[bytes, bytes]] = []
    if xff is not None:
        headers.append((b"x-forwarded-for", xff.encode()))
    scope: dict[str, object] = {"type": "http", "headers": headers}
    if client_host is not None:
        scope["client"] = (client_host, 12345)
    return Request(scope)  # type: ignore[arg-type]


def test_rightmost_entry_is_returned_with_default_proxy_count(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(limiter_module, "_proxy_count", 1)
    req = _request_with("1.2.3.4, 5.6.7.8, 9.10.11.12")
    assert _client_ip(req) == "9.10.11.12"


def test_second_from_right_when_proxy_count_is_2(monkeypatch: pytest.MonkeyPatch) -> None:
    # TRUSTED_PROXY_COUNT=2 simulates "Front Door in front of Envoy":
    # Envoy appends its peer (Front Door edge), so the real client IP
    # is one entry further left.
    monkeypatch.setattr(limiter_module, "_proxy_count", 2)
    req = _request_with("1.2.3.4, 5.6.7.8, 9.10.11.12")
    assert _client_ip(req) == "5.6.7.8"


def test_falls_back_to_client_host_when_xff_shorter_than_proxy_count(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # If the header has fewer entries than expected, do NOT silently
    # return the leftmost entry (spoofable); fall through to the
    # transport-level peer.
    monkeypatch.setattr(limiter_module, "_proxy_count", 3)
    req = _request_with("1.2.3.4, 5.6.7.8")
    assert _client_ip(req) == "10.0.0.1"


def test_a_second_xff_header_line_is_the_one_the_proxy_appended(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # The client sent its own X-Forwarded-For line; the proxy appended to the last one. Keying on
    # the first line would let the client pick its own rate-limit bucket.
    monkeypatch.setattr(limiter_module, "_proxy_count", 1)
    scope: dict[str, object] = {
        "type": "http",
        "headers": [
            (b"x-forwarded-for", b"6.6.6.6"),
            (b"x-forwarded-for", b"9.10.11.12"),
        ],
        "client": ("10.0.0.1", 12345),
    }
    assert _client_ip(Request(scope)) == "9.10.11.12"  # type: ignore[arg-type]


def test_falls_back_to_client_host_when_xff_absent() -> None:
    req = _request_with(None)
    assert _client_ip(req) == "10.0.0.1"


def test_falls_back_to_constant_when_neither_xff_nor_client(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(limiter_module, "_proxy_count", 1)
    req = _request_with(None, client_host=None)
    assert _client_ip(req) == "127.0.0.1"


def test_whitespace_and_empty_segments_are_ignored(monkeypatch: pytest.MonkeyPatch) -> None:
    # Malformed XFF headers should not shift the proxy count off by one.
    monkeypatch.setattr(limiter_module, "_proxy_count", 1)
    req = _request_with("  1.2.3.4 , , 5.6.7.8 ,  ")
    assert _client_ip(req) == "5.6.7.8"


def test_trusted_proxy_count_zero_is_clamped_to_one(monkeypatch: pytest.MonkeyPatch) -> None:
    # parts[-0] == parts[0] (leftmost, attacker-controlled) — silent bypass.
    # Parser must clamp to >= 1.
    monkeypatch.setenv("TRUSTED_PROXY_COUNT", "0")
    assert limiter_module._parse_trusted_proxy_count() == 1


def test_trusted_proxy_count_negative_is_clamped_to_one(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("TRUSTED_PROXY_COUNT", "-5")
    assert limiter_module._parse_trusted_proxy_count() == 1
