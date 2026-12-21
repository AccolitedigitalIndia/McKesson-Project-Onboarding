"""Shared test values. The service refuses to run without service keys, so tests that build
``Settings`` by hand use these (and send the key of a service that may call the route)."""

from __future__ import annotations

from collections.abc import Generator
from typing import Any

import httpx
from authz_core import declaration_of
from authz_core.audit import _entries
from fastapi import FastAPI
from fastapi.testclient import TestClient
from starlette.routing import Match

from app.callers import BFF_CUSTOMER, BFF_INTERNAL, INVITATION_SERVICE, WORKFLOW_RUNNER
from app.config import MIN_TOKEN_LENGTH, Settings

# One key per calling service, as in production.
TEST_SERVICE_TOKENS = {
    BFF_INTERNAL: "test-internal-key-" + "i" * MIN_TOKEN_LENGTH,
    INVITATION_SERVICE: "test-invitation-key-" + "v" * MIN_TOKEN_LENGTH,
    BFF_CUSTOMER: "test-customer-key-" + "c" * MIN_TOKEN_LENGTH,
    WORKFLOW_RUNNER: "test-runner-key-" + "r" * MIN_TOKEN_LENGTH,
}
# The admin service's key: it may call the role and access routes, not the invitation ones.
TEST_SERVICE_TOKEN = TEST_SERVICE_TOKENS[BFF_INTERNAL]
SERVICE_HEADERS = {"x-service-token": TEST_SERVICE_TOKEN}


def key_for_route(app: FastAPI, method: str, path: str) -> str | None:
    """The key of the first service the route admits, so a test of a route's behaviour need not
    know which service owns it (who may call what is tested in ``test_service_callers.py``)."""
    scope = {"type": "http", "path": path, "method": method}
    for entry in _entries(app.routes):  # an included router is one entry: look inside it
        route = entry.api
        if route is None:
            continue
        match, _ = route.matches(scope)
        if match is Match.FULL:
            declaration = declaration_of(route.endpoint)
            if declaration is not None and declaration.callers:
                return TEST_SERVICE_TOKENS[declaration.callers[0]]
            return None
    return None


class AsTheRouteCaller(httpx.Auth):
    """For an ``httpx.AsyncClient``: signs each request with its route's key. An explicit
    ``x-service-token`` header is left alone."""

    def __init__(self, app: FastAPI) -> None:
        self._app = app

    def auth_flow(self, request: httpx.Request) -> Generator[httpx.Request, httpx.Response, None]:
        if "x-service-token" not in request.headers:
            key = key_for_route(self._app, request.method, request.url.path)
            if key is not None:
                request.headers["x-service-token"] = key
        yield request


class RouteCallerClient(TestClient):
    """A ``TestClient`` that does the same (it cannot take an ``httpx.Auth``)."""

    def __init__(self, app: FastAPI) -> None:
        super().__init__(app)
        self._route_app = app

    def request(self, method: str, url: Any, **kwargs: Any) -> Any:  # type: ignore[override]
        headers = dict(kwargs.pop("headers", None) or {})
        if not any(name.lower() == "x-service-token" for name in headers):
            key = key_for_route(self._route_app, method, str(url).split("?")[0])
            if key is not None:
                headers["x-service-token"] = key
        return super().request(method, url, headers=headers, **kwargs)


def make_settings(database_url: str = "postgresql://u:p@localhost:1/none", **kw: Any) -> Settings:
    """``Settings`` with the test service keys (override with ``service_tokens=...``)."""
    kw.setdefault("service_tokens", TEST_SERVICE_TOKENS)
    return Settings(database_url=database_url, **kw)


def events(logs: list[dict[str, Any]], *, timed: bool = True) -> list[dict[str, Any]]:
    """Captured log entries as ``{"event": ..., **fields}``.

    ``log_level`` is dropped. With ``timed`` every entry must carry a ``duration_ms`` that is a
    non-negative number (the standard asks for it on each database call); it is removed so the
    rest can be compared exactly.
    """
    out: list[dict[str, Any]] = []
    for entry in logs:
        item = {k: v for k, v in entry.items() if k != "log_level"}
        if timed:
            duration = item.pop("duration_ms")  # a missing one is the failure
            assert isinstance(duration, int | float) and duration >= 0, item
        out.append(item)
    return out
