"""/health with PostgreSQL unreachable — a real connection attempt, no mocks."""

from __future__ import annotations

from app import __version__
from app.config import Settings
from app.main import create_app
from fastapi.testclient import TestClient


def test_health_returns_503_when_database_is_unreachable(
    unreachable_settings: Settings,
) -> None:
    with TestClient(create_app(unreachable_settings)) as client:
        response = client.get("/health")

    assert response.status_code == 503
    assert response.json() == {
        "status": "unavailable",
        "version": __version__,
        "database": "unreachable",
    }
    # No driver/connection details leak into the response.
    assert "127.0.0.1" not in response.text


def test_app_starts_without_a_reachable_database(unreachable_settings: Settings) -> None:
    # Connections are lazy: the process must boot (so probes can report 503)
    # rather than crash-loop while the database is down.
    with TestClient(create_app(unreachable_settings)) as client:
        assert client.get("/openapi.json").status_code == 200


def test_request_id_is_propagated(unreachable_settings: Settings) -> None:
    with TestClient(create_app(unreachable_settings)) as client:
        response = client.get("/openapi.json", headers={"x-request-id": "abc-123"})
    assert response.headers["x-request-id"] == "abc-123"


def test_livez_does_not_touch_the_database(unreachable_settings: Settings) -> None:
    with TestClient(create_app(unreachable_settings)) as client:
        response = client.get("/livez")
    assert response.status_code == 200
    assert response.json() == {"status": "ok", "version": __version__}


def test_malformed_request_id_is_replaced(unreachable_settings: Settings) -> None:
    with TestClient(create_app(unreachable_settings)) as client:
        response = client.get("/livez", headers={"x-request-id": "bad id\twith spaces" + "x" * 200})
    replaced = response.headers["x-request-id"]
    assert replaced != "bad id\twith spaces"
    assert len(replaced) == 36  # a fresh uuid4


def test_unhandled_error_returns_500_with_request_id(unreachable_settings: Settings) -> None:
    app = create_app(unreachable_settings)

    @app.get("/boom")
    async def boom() -> None:
        raise RuntimeError("kaboom")

    with TestClient(app, raise_server_exceptions=False) as client:
        response = client.get("/boom", headers={"x-request-id": "trace-1"})
    assert response.status_code == 500
    assert response.json() == {"detail": "Internal Server Error"}
    assert response.headers["x-request-id"] == "trace-1"
    assert "kaboom" not in response.text
