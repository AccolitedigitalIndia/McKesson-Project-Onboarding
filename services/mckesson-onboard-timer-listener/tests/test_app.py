from __future__ import annotations

from app.config import Settings
from app.main import create_app
from fastapi.testclient import TestClient


def _app() -> TestClient:
    settings = Settings(
        runner_url="http://runner:8004",
        runner_event_source_key="k" * 24,
        receiver_enabled=False,
    )
    return TestClient(create_app(settings))


def test_livez_answers_without_azure() -> None:
    with _app() as client:
        assert client.get("/livez").json()["status"] == "ok"


def test_health_answers_and_says_the_receiver_is_off() -> None:
    with _app() as client:
        body = client.get("/health").json()
        assert body["status"] == "ok"
        assert body["receiver"] == "off"


def test_there_is_no_event_route() -> None:
    with _app() as client:
        assert client.post("/events", json={}).status_code in (401, 404, 405)
