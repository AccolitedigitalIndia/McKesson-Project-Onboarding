from __future__ import annotations

import pytest
from app.config import Settings
from app.main import create_app
from fastapi.testclient import TestClient


def _app() -> TestClient:
    settings = Settings(
        runner_url="http://runner:8004",
        runner_timer_key="k" * 24,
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


def test_health_is_503_when_the_receive_loop_has_died() -> None:
    import asyncio

    async def died() -> None:
        raise RuntimeError("loop crashed")

    with _app() as client:
        loop = asyncio.new_event_loop()
        task = loop.create_task(died())
        loop.run_until_complete(asyncio.gather(task, return_exceptions=True))
        client.app.state.receiver_task = task  # type: ignore[attr-defined]
        response = client.get("/health")
        loop.close()
    assert response.status_code == 503
    assert response.json()["receiver"] == "stopped"


def test_the_http_client_is_closed_when_the_receiver_cannot_be_opened(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A start-up failure must not leave the client it already made open."""
    import httpx

    closed: list[bool] = []
    real_aclose = httpx.AsyncClient.aclose

    async def tracked_aclose(self: httpx.AsyncClient) -> None:
        closed.append(True)
        await real_aclose(self)

    async def boom(settings: object) -> None:
        raise RuntimeError("cannot open the receiver")

    monkeypatch.setattr(httpx.AsyncClient, "aclose", tracked_aclose)
    monkeypatch.setattr("app.main.open_receiver", boom)
    settings = Settings(
        runner_url="http://runner:8004",
        runner_timer_key="k" * 24,
        receiver_enabled=True,
        environment="local",
        servicebus_queue="timers",
        servicebus_connection_string="Endpoint=sb://x.servicebus.windows.net/;SharedAccessKeyName=k;SharedAccessKey=v",  # noqa: E501
    )
    with (
        pytest.raises(RuntimeError, match="cannot open the receiver"),
        TestClient(create_app(settings)),
    ):
        pass
    assert closed == [True]


def test_a_receiver_that_ended_with_an_error_is_logged_when_the_app_stops(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """Stopping must not swallow the error silently: it says the receiver had ended with one."""

    async def open_fake(settings: object) -> tuple[object, object, object]:
        async def close() -> None:
            return None

        return object(), None, close

    async def crash(*args: object, **kwargs: object) -> None:
        raise RuntimeError("receiver crashed")

    monkeypatch.setattr("app.main.open_receiver", open_fake)
    monkeypatch.setattr("app.main.run_receiver", crash)
    settings = Settings(
        runner_url="http://runner:8004",
        runner_timer_key="k" * 24,
        receiver_enabled=True,
        environment="local",
        servicebus_queue="timers",
        servicebus_connection_string="Endpoint=sb://x.servicebus.windows.net/;SharedAccessKeyName=k;SharedAccessKey=v",  # noqa: E501
    )
    with TestClient(create_app(settings)):
        pass
    # the app sets its logging up when it starts, so the line is read from what it printed
    printed = capsys.readouterr().out
    assert printed.count('"event": "receiver_ended_with_error"') == 1
    assert '"error_type": "RuntimeError"' in printed
