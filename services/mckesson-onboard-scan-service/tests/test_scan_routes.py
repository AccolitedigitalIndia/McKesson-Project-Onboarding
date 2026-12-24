"""POST /scan and the health routes, with a scripted scanner."""

from __future__ import annotations

from typing import Any

from app.clamd import ScannerUnavailable, ScanVerdict
from app.main import create_app
from fastapi.testclient import TestClient
from testing.helpers import FakeClamd, SettingsFactory

KEY = "k3y-" + "x" * 24
HEADERS = {"X-API-Key": KEY, "Content-Type": "application/octet-stream"}


def _client(make_settings: SettingsFactory, clamd: FakeClamd, **overrides: Any) -> TestClient:
    settings = make_settings(internal_api_key=KEY, **overrides)
    return TestClient(create_app(settings, clamd=clamd))  # type: ignore[arg-type]


def test_clean_file(make_settings: SettingsFactory) -> None:
    clamd = FakeClamd()
    with _client(make_settings, clamd) as client:
        response = client.post("/scan", content=b"%PDF-1.4 hello", headers=HEADERS)
    assert response.status_code == 200
    assert response.json() == {"status": "clean", "signature": None, "size_bytes": 14}
    assert clamd.received == b"%PDF-1.4 hello"


def test_infected_file(make_settings: SettingsFactory) -> None:
    clamd = FakeClamd(verdict=ScanVerdict(infected=True, signature="Eicar-Test-Signature"))
    with _client(make_settings, clamd) as client:
        response = client.post("/scan", content=b"X", headers=HEADERS)
    assert response.status_code == 200
    assert response.json()["status"] == "infected"
    assert response.json()["signature"] == "Eicar-Test-Signature"


def test_scanner_down_is_503(make_settings: SettingsFactory) -> None:
    clamd = FakeClamd(error=ScannerUnavailable("ConnectionRefusedError"))
    with _client(make_settings, clamd) as client:
        response = client.post("/scan", content=b"X", headers=HEADERS)
    assert response.status_code == 503


def test_too_large_by_declared_length_is_413(make_settings: SettingsFactory) -> None:
    with _client(make_settings, FakeClamd(), max_scan_bytes=5) as client:
        response = client.post("/scan", content=b"123456", headers=HEADERS)
    assert response.status_code == 413


def test_health_follows_clamd(make_settings: SettingsFactory) -> None:
    with _client(make_settings, FakeClamd(alive=True)) as client:
        assert client.get("/health").json()["clamd"] == "ok"
        assert client.get("/livez").status_code == 200
    with _client(make_settings, FakeClamd(alive=False)) as client:
        response = client.get("/health")
        assert response.status_code == 503
        assert response.json()["clamd"] == "unreachable"
        assert client.get("/livez").status_code == 200  # liveness never asks clamd
