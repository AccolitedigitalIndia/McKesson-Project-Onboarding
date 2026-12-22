"""AC1: a correlation ID appears in every log line and in every response."""

from __future__ import annotations

import io

from fastapi import FastAPI, Request
from fastapi.testclient import TestClient
from mckesson_logging import CorrelationMiddleware, bind_user_context
from starlette.middleware.base import BaseHTTPMiddleware

from .conftest import field, json_lines

TRACE_ID = "4bf92f3577b34da6a3ce929d0e0e4736"
TRACEPARENT = f"00-{TRACE_ID}-00f067aa0ba902b7-01"


def test_response_carries_generated_request_id(client: TestClient) -> None:
    assert client.get("/ok").headers["x-request-id"]


def test_valid_inbound_request_id_is_echoed(client: TestClient) -> None:
    response = client.get("/ok", headers={"X-Request-ID": "abc-123"})
    assert response.headers["x-request-id"] == "abc-123"


def test_unsafe_inbound_request_id_is_replaced(client: TestClient) -> None:
    rid = client.get("/ok", headers={"X-Request-ID": "bad id\twith spaces"}).headers["x-request-id"]
    assert rid != "bad id\twith spaces" and len(rid) <= 64


def test_overlong_inbound_request_id_is_replaced(client: TestClient) -> None:
    rid = client.get("/ok", headers={"X-Request-ID": "a" * 200}).headers["x-request-id"]
    assert rid != "a" * 200 and len(rid) <= 64


def test_traceparent_trace_id_becomes_the_correlation_id(client: TestClient) -> None:
    response = client.get("/ok", headers={"traceparent": TRACEPARENT})
    assert response.headers["x-request-id"] == TRACE_ID


def test_all_zero_traceparent_is_ignored(client: TestClient) -> None:
    zero = f"00-{'0' * 32}-{'0' * 16}-01"
    assert client.get("/ok", headers={"traceparent": zero}).headers["x-request-id"] != "0" * 32


def test_malformed_traceparent_is_ignored(client: TestClient) -> None:
    rid = client.get("/ok", headers={"traceparent": "not-a-traceparent"}).headers["x-request-id"]
    assert rid != "not-a-traceparent"


def test_traceparent_wins_over_x_request_id(client: TestClient) -> None:
    headers = {"traceparent": TRACEPARENT, "X-Request-ID": "other-id"}
    assert client.get("/ok", headers=headers).headers["x-request-id"] == TRACE_ID


def test_health_response_carries_request_id(client: TestClient) -> None:
    assert client.get("/health").headers["x-request-id"]


def test_error_response_carries_request_id(client: TestClient) -> None:
    response = client.get("/boom", headers={"X-Request-ID": "err-1"})
    assert response.status_code == 500 and response.headers["x-request-id"] == "err-1"


def test_every_request_log_line_carries_the_request_id(
    log_output: io.StringIO, client: TestClient
) -> None:
    rid = client.get("/ok", headers={"X-Request-ID": "line-check"}).headers["x-request-id"]
    lines = [e for e in json_lines(log_output) if e.get("event") == "request_completed"]
    assert lines and all(entry["request_id"] == rid for entry in lines)


def test_trace_id_is_logged_when_traceparent_is_sent(
    log_output: io.StringIO, client: TestClient
) -> None:
    client.get("/ok", headers={"traceparent": TRACEPARENT})
    done = next(e for e in json_lines(log_output) if e.get("event") == "request_completed")
    assert done["trace_id"] == TRACE_ID == done["request_id"]


def test_successful_health_probe_is_not_logged_at_info(
    log_output: io.StringIO, client: TestClient
) -> None:
    client.get("/health")
    assert not [e for e in json_lines(log_output) if field(e, "path") == "/health"]


def test_failing_health_probe_is_still_logged(log_output: io.StringIO, make_app) -> None:  # type: ignore[no-untyped-def]
    app = make_app()

    @app.get("/health")
    async def health() -> None:
        raise RuntimeError("down")

    TestClient(app, raise_server_exceptions=False).get("/health")
    events = {e["event"] for e in json_lines(log_output) if field(e, "path") == "/health"}
    assert {"unhandled_exception", "request_completed"} <= events


def test_non_http_scopes_pass_through_untouched() -> None:
    """Lifespan/websocket scopes must reach the wrapped app unchanged."""
    seen: list[str] = []

    async def inner(scope, receive, send):  # type: ignore[no-untyped-def]
        seen.append(scope["type"])

    import asyncio

    asyncio.run(CorrelationMiddleware(inner)({"type": "lifespan"}, None, None))  # type: ignore[arg-type]
    assert seen == ["lifespan"]


def test_user_context_reaches_middleware_log_lines_across_child_tasks(
    log_output: io.StringIO,
) -> None:
    """SlowAPI's BaseHTTPMiddleware runs the route in a child task; a contextvar set there is lost.

    bind_user_context also stores the fields in the shared ASGI scope, so the correlation
    middleware's own `unhandled_exception` and `request_completed` lines still carry them.
    """

    class PassThrough(BaseHTTPMiddleware):
        async def dispatch(self, request, call_next):  # type: ignore[no-untyped-def]
            return await call_next(request)

    app = FastAPI()
    app.add_middleware(PassThrough)
    app.add_middleware(CorrelationMiddleware)

    @app.get("/customers/{customer_id}/boom")
    async def boom(request: Request, customer_id: str) -> None:
        bind_user_context(request.scope, idp_user_id="00u-abc", customer_id=customer_id)
        raise RuntimeError("x")

    TestClient(app, raise_server_exceptions=False).get("/customers/cust-9/boom")
    events = {e["event"]: e for e in json_lines(log_output)}
    for name in ("unhandled_exception", "request_completed"):
        assert events[name]["idp_user_id"] == "00u-abc"
        assert events[name]["attributes"]["customer_id"] == "cust-9"
        assert "tenant_id" not in events[name]  # a client-supplied slug is not a tenant uid


def test_empty_user_context_values_are_not_bound(log_output: io.StringIO, make_app) -> None:  # type: ignore[no-untyped-def]
    app = make_app()

    @app.get("/x")
    async def x(request: Request) -> dict[str, str]:
        bind_user_context(request.scope, idp_user_id="00u-1", customer_id=None)
        return {}

    TestClient(app).get("/x")
    done = next(e for e in json_lines(log_output) if e.get("event") == "request_completed")
    assert done["idp_user_id"] == "00u-1" and "customer_id" not in done.get("attributes", {})
