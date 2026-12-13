"""Smoke tests for the /health endpoint and request-id middleware."""

from __future__ import annotations

from app.main import app
from fastapi.testclient import TestClient


def test_health_returns_200() -> None:
    with TestClient(app) as client:
        response = client.get("/health")
        assert response.status_code == 200
        assert response.json() == {"status": "ok", "version": "0.1.0"}


def test_request_id_echoed_when_valid() -> None:
    with TestClient(app) as client:
        # /foo is an unrouted path — forces a 404 so the test doesn't silently
        # change behavior if a real route is ever added at that path.
        response = client.get("/foo", headers={"x-request-id": "abc-123"})
        assert response.status_code == 404
        assert response.headers.get("x-request-id") == "abc-123"


def test_request_id_generated_when_invalid() -> None:
    with TestClient(app) as client:
        # Injection attempt — should be rejected and replaced with a UUID
        response = client.get("/foo", headers={"x-request-id": "bad\r\nX-Evil: 1"})
        assert response.status_code == 404
        echoed = response.headers.get("x-request-id", "")
        assert echoed != "bad\r\nX-Evil: 1"
        assert len(echoed) > 0
