"""The Temporal UI through the staff BFF: read only, no session sent on, off by default."""

from __future__ import annotations

from collections.abc import AsyncIterator

import httpx
import pytest
from app.authz_wiring import build_interceptor
from app.deps import current_staff
from app.routes import temporal_ui
from authz_core import assert_routes_declared
from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient


def _app(seen: list[httpx.Request], *, guarded: bool = False) -> FastAPI:
    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(
            200,
            content=b"<html>temporal</html>",
            headers={"content-type": "text/html", "set-cookie": "x=1", "x-secret": "no"},
        )

    async def ui_client() -> AsyncIterator[httpx.AsyncClient]:
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            yield client

    # guarded: the real interceptor (docs off, as the service runs); else only the route itself
    app = FastAPI(
        dependencies=[Depends(build_interceptor())] if guarded else [],
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
    )
    app.include_router(temporal_ui.router)
    app.dependency_overrides[current_staff] = lambda: object()
    app.dependency_overrides[temporal_ui.get_ui_client] = ui_client
    return app


@pytest.fixture(autouse=True)
def configured(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("TEMPORAL_UI_INTERNAL_URL", "http://temporal-web:8080/")


def test_the_route_declares_who_may_call_it() -> None:
    assert_routes_declared(_app([], guarded=True))  # raises when the route has no declaration


def test_nobody_without_a_session_gets_through() -> None:
    seen: list[httpx.Request] = []
    app = _app(seen, guarded=True)
    del app.dependency_overrides[current_staff]  # the real sign-in check
    assert TestClient(app).get("/temporal/").status_code == 401
    assert seen == []


def test_a_get_goes_to_the_ui_with_its_prefix_and_query() -> None:
    seen: list[httpx.Request] = []
    response = TestClient(_app(seen)).get(
        "/temporal/namespaces/onboard-dev/workflows?query=a&query=b",
        cookies={"session": "secret"},
        headers={"authorization": "Bearer x"},
    )
    assert response.status_code == 200
    assert response.text == "<html>temporal</html>"
    [request] = seen
    assert str(request.url) == (
        "http://temporal-web:8080/temporal/namespaces/onboard-dev/workflows?query=a&query=b"
    )
    # nothing of the person's session is sent to the UI
    assert "cookie" not in request.headers
    assert "authorization" not in request.headers
    # nothing but the body's type comes back
    assert response.headers["content-type"].startswith("text/html")
    assert "set-cookie" not in response.headers
    assert "x-secret" not in response.headers


def test_the_root_of_the_prefix_works() -> None:
    seen: list[httpx.Request] = []
    assert TestClient(_app(seen)).get("/temporal").status_code == 200
    assert seen[0].url.path == "/temporal"


@pytest.mark.parametrize("method", ["post", "put", "patch", "delete"])
def test_only_reading_goes_through(method: str) -> None:
    seen: list[httpx.Request] = []
    client = TestClient(_app(seen))
    response = getattr(client, method)(
        "/temporal/api/v1/namespaces/onboard-dev/workflows/x/terminate"
    )
    assert response.status_code == 405
    assert seen == []  # nothing reached the UI


def test_an_unreachable_ui_is_a_502() -> None:
    def refuse(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("down")

    async def ui_client() -> AsyncIterator[httpx.AsyncClient]:
        async with httpx.AsyncClient(transport=httpx.MockTransport(refuse)) as client:
            yield client

    app = _app([])
    app.dependency_overrides[temporal_ui.get_ui_client] = ui_client
    assert TestClient(app).get("/temporal/").status_code == 502


def test_without_an_address_it_is_a_503(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("TEMPORAL_UI_INTERNAL_URL")
    assert TestClient(_app([])).get("/temporal/").status_code == 503


def test_it_is_off_unless_switched_on(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("TEMPORAL_UI_PROXY", raising=False)
    assert not temporal_ui.enabled()
    monkeypatch.setenv("TEMPORAL_UI_PROXY", "true")
    assert temporal_ui.enabled()
