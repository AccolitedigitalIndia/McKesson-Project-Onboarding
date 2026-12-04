"""Tests for slowapi rate limiting: health exemption, per-endpoint caps,
and X-Forwarded-For keying."""

from __future__ import annotations

from collections.abc import Iterator

import pytest
from app.limiter import limiter
from app.main import app
from fastapi.testclient import TestClient
from httpx import Response


@pytest.fixture(autouse=True)
def _reset_limiter() -> Iterator[None]:
    # limiter.reset() is slowapi 0.1.x's documented way to clear the
    # in-memory storage between tests. Without it, counters accumulate
    # across tests in the same pytest session (the Limiter is a module-
    # level singleton), and re-running a single test would find stale
    # budget from the prior run. pyproject.toml pins slowapi to ^0.1.9
    # so an upstream breaking change surfaces as a loud CI failure rather
    # than silent test coupling.
    limiter.reset()
    yield
    limiter.reset()


# A rate-limited route (20/min per client IP) that is cheap and deterministic: a Rule-1-shaped body
# resolves without a model call.
_CLASSIFY_BODY = {"dea": "AB1234567", "npi": "1234567890", "stateLicenseNumber": "PH-12345"}


def _classify(client: TestClient, auth: dict[str, str], forwarded_for: str) -> Response:
    return client.post(
        "/intake/classify",
        json=_CLASSIFY_BODY,
        headers={**auth, "x-forwarded-for": forwarded_for},
    )


def test_health_is_exempt_from_rate_limiting() -> None:
    # default_limits is 100/min; hit /health well past that from one IP
    # to prove the @limiter.exempt on the handler takes precedence.
    with TestClient(app) as client:
        for _ in range(150):
            r = client.get("/health", headers={"x-forwarded-for": "10.0.0.1"})
            assert r.status_code == 200


def test_classify_limits_at_20_per_minute(mock_jwt_headers: dict[str, str]) -> None:
    with TestClient(app) as client:
        for i in range(20):
            r = _classify(client, mock_jwt_headers, "10.0.0.2")
            assert r.status_code == 200, f"req #{i} unexpectedly failed: {r.status_code} {r.text}"

        # The 21st request from the same client IP gets rate-limited.
        assert _classify(client, mock_jwt_headers, "10.0.0.2").status_code == 429


def test_rate_limit_uses_rightmost_xff_entry(mock_jwt_headers: dict[str, str]) -> None:
    # Simulates a client trying to bypass per-IP limits by rotating the
    # leftmost XFF entry every request. Envoy would still append the real
    # peer IP on the right, so the rightmost entry is stable across requests
    # from the same client and the rate limit must hold.
    with TestClient(app) as client:
        for i in range(20):
            # Rotating leftmost ("fake_N"), stable rightmost ("10.0.0.99")
            r = _classify(client, mock_jwt_headers, f"fake_{i}, 10.0.0.99")
            assert r.status_code == 200, f"req #{i} unexpectedly failed: {r.status_code} {r.text}"

        # 21st request from the same rightmost IP gets rate-limited regardless
        # of what the attacker puts on the left.
        assert _classify(client, mock_jwt_headers, "different_fake, 10.0.0.99").status_code == 429


def test_rate_limit_is_keyed_by_forwarded_for(mock_jwt_headers: dict[str, str]) -> None:
    # Burn the budget for one client IP.
    with TestClient(app) as client:
        for _ in range(20):
            _classify(client, mock_jwt_headers, "10.0.0.3")

        # Same IP is now throttled.
        assert _classify(client, mock_jwt_headers, "10.0.0.3").status_code == 429

        # A different client IP still has a full bucket.
        assert _classify(client, mock_jwt_headers, "10.0.0.4").status_code == 200


def test_documents_upload_limits_at_10_per_minute(
    mock_jwt_headers: dict[str, str],
) -> None:
    # /documents/upload caps at 10/min per IP. Each upload is up to 10 MB,
    # so a tighter cap than the 100/min global is the cheap defense.
    files = {"file": ("license.pdf", b"%PDF-1.4 stub", "application/pdf")}
    ip_headers = {"x-forwarded-for": "10.0.0.7"}
    auth_and_ip = {**mock_jwt_headers, **ip_headers}
    with TestClient(app) as client:
        for i in range(10):
            r = client.post("/documents/upload", headers=auth_and_ip, files=files)
            assert r.status_code == 200, f"req #{i} unexpectedly failed: {r.status_code} {r.text}"

        r = client.post("/documents/upload", headers=auth_and_ip, files=files)
        assert r.status_code == 429


def test_429_response_includes_retry_after_header(mock_jwt_headers: dict[str, str]) -> None:
    with TestClient(app) as client:
        for _ in range(20):
            _classify(client, mock_jwt_headers, "10.0.0.5")
        r = _classify(client, mock_jwt_headers, "10.0.0.5")
        assert r.status_code == 429

        # headers_enabled=True on the Limiter emits Retry-After. Per RFC
        # 7231, the value is seconds — assert it parses as a non-negative
        # integer rather than just existing.
        retry_after = r.headers.get("retry-after")
        assert retry_after is not None, "expected Retry-After header on 429"
        assert retry_after.isdigit(), f"Retry-After not an integer: {retry_after!r}"
        assert int(retry_after) >= 0
