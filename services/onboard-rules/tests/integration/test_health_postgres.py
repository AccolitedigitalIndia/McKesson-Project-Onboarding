"""/health against a real, migrated PostgreSQL."""

from __future__ import annotations

from app import __version__
from fastapi.testclient import TestClient


def test_health_is_ok_when_database_is_reachable(client: TestClient) -> None:
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json()["status"] == "ok"
    assert response.json()["version"] == __version__


def test_livez_does_not_need_the_database(client: TestClient) -> None:
    assert client.get("/livez").status_code == 200
