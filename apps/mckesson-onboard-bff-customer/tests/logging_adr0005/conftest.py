"""Fixtures shared by the ADR-0005 logging tests."""

from __future__ import annotations

import io
import json
import logging

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from mckesson_logging import (
    ENVELOPE_FIELDS,
    CorrelationMiddleware,
    clear_request_context,
    configure_logging,
)


@pytest.fixture(autouse=True)
def _clean_log_context():  # type: ignore[no-untyped-def]
    """Start and end every test with an empty logging context.

    Other tests call get_auth_context() directly in the main thread, which binds idp_user_id into
    that thread's contextvars; TestClient copies the caller's context into the requests it runs.
    In the app the middleware clears the context per request, so this only matters for tests.
    """
    clear_request_context()
    yield
    clear_request_context()


@pytest.fixture
def log_output(monkeypatch: pytest.MonkeyPatch) -> io.StringIO:
    """Capture the JSON log output in a buffer the test owns.

    Forces JSON (other tests leave LOG_FORMAT=console behind) and adds our own handler next to the
    root one, so the result does not depend on pytest's capsys / caplog stream handling.
    """
    monkeypatch.setenv("LOG_FORMAT", "json")
    configure_logging("INFO")
    buffer = io.StringIO()
    root = logging.getLogger()
    handler = logging.StreamHandler(buffer)
    handler.setFormatter(root.handlers[0].formatter)
    root.addHandler(handler)
    return buffer


def json_lines(buffer: io.StringIO) -> list[dict[str, object]]:
    """Parsed JSON log lines written so far."""
    return [json.loads(x) for x in buffer.getvalue().splitlines() if x.startswith("{")]


def field(entry: dict[str, object], name: str) -> object:
    """A field of a log line under the log contract. An envelope field is read from the top level
    only (one misplaced into ``attributes`` is not found, so a test fails on it); any other name
    comes from ``attributes``, else ``attributes.http`` (``method``, ``path``, ``status_code``)."""
    if name in ENVELOPE_FIELDS:
        return entry.get(name)
    attributes = entry.get("attributes")
    if not isinstance(attributes, dict):
        return None
    if name in attributes:
        return attributes[name]
    http = attributes.get("http")
    return http.get(name) if isinstance(http, dict) else None


@pytest.fixture
def make_app(log_output: io.StringIO):  # type: ignore[no-untyped-def]
    """Factory for a bare FastAPI app wrapped in CorrelationMiddleware."""

    def _make() -> FastAPI:
        app = FastAPI()
        app.add_middleware(CorrelationMiddleware)
        return app

    return _make


@pytest.fixture
def client(make_app) -> TestClient:  # type: ignore[no-untyped-def]
    """App with /ok, /health and /boom (an unhandled error containing a secret and an email)."""
    app = make_app()

    @app.get("/ok")
    async def ok() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/health")
    async def health() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/boom")
    async def boom() -> None:
        raise RuntimeError("db password=hunter2 for jane.doe@example.com")

    return TestClient(app, raise_server_exceptions=False)
