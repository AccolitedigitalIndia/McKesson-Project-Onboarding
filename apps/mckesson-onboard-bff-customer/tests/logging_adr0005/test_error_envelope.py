"""AC2: an unhandled error is logged with context and the user gets a message with a reference."""

from __future__ import annotations

import io

from fastapi import FastAPI
from fastapi.responses import StreamingResponse
from fastapi.testclient import TestClient
from mckesson_logging import CorrelationMiddleware, error_envelope
from shared_api.schemas import ErrorEnvelope

from .conftest import field, json_lines


def test_unhandled_error_returns_the_envelope_with_a_matching_reference(
    client: TestClient,
) -> None:
    response = client.get("/boom", headers={"X-Request-ID": "err-ref-1"})
    assert response.status_code == 500
    envelope = ErrorEnvelope.model_validate(response.json())
    assert envelope.error.reference == "err-ref-1" == response.headers["x-request-id"]
    assert envelope.error.code == "internal_error"


def test_error_message_is_plain_language_and_leaks_nothing(client: TestClient) -> None:
    response = client.get("/boom")
    body = response.text
    assert "hunter2" not in body and "RuntimeError" not in body and "Traceback" not in body
    assert "jane.doe" not in body
    assert response.json()["error"]["message"]


def test_unhandled_error_is_logged_with_reference_and_context(
    log_output: io.StringIO, client: TestClient
) -> None:
    client.get("/boom", headers={"X-Request-ID": "err-ref-2"})
    entry = next(e for e in json_lines(log_output) if e.get("event") == "unhandled_exception")
    assert entry["level"] == "error"
    assert entry["request_id"] == "err-ref-2"
    assert field(entry, "path") == "/boom" and field(entry, "method") == "GET"
    assert "exception" in entry  # traceback is attached


def test_request_completed_is_logged_with_status_500(
    log_output: io.StringIO, client: TestClient
) -> None:
    client.get("/boom", headers={"X-Request-ID": "err-ref-3"})
    done = next(e for e in json_lines(log_output) if e.get("event") == "request_completed")
    assert field(done, "status_code") == 500 and done["request_id"] == "err-ref-3"


def test_logged_traceback_is_masked(log_output: io.StringIO, client: TestClient) -> None:
    client.get("/boom")
    out = log_output.getvalue()
    assert "jane.doe@example.com" not in out and "hunter2" not in out
    assert "j***@e***.com" in out


def test_handled_http_errors_are_not_turned_into_the_envelope(make_app) -> None:  # type: ignore[no-untyped-def]
    from fastapi import HTTPException

    app = make_app()

    @app.get("/missing")
    async def missing() -> None:
        raise HTTPException(status_code=404, detail="nope")

    response = TestClient(app).get("/missing")
    assert response.status_code == 404 and response.json() == {"detail": "nope"}
    assert response.headers["x-request-id"]  # still correlated


def test_error_after_the_response_started_is_logged_and_reraised(
    log_output: io.StringIO,
) -> None:
    """Once headers are sent a 500 envelope is impossible: log it and let the error propagate."""
    app = FastAPI()
    app.add_middleware(CorrelationMiddleware)

    @app.get("/stream")
    async def stream() -> StreamingResponse:
        async def gen():  # type: ignore[no-untyped-def]
            yield b"first-chunk"
            raise RuntimeError("mid-stream failure")

        return StreamingResponse(gen())

    try:
        TestClient(app, raise_server_exceptions=False).get("/stream")
    except Exception:  # noqa: BLE001 - the client may surface the aborted stream
        pass
    events = [e["event"] for e in json_lines(log_output)]
    assert "unhandled_exception" in events


def test_error_envelope_matches_the_shared_schema() -> None:
    ErrorEnvelope.model_validate(error_envelope("ref-1"))


def test_error_envelope_falls_back_to_the_generic_message_for_unknown_codes() -> None:
    generic = error_envelope("r")["error"]["message"]
    assert error_envelope("r", code="something_new")["error"]["message"] == generic
