"""OpenTelemetry: trace correlation, propagation, span masking, no-endpoint operation."""

from __future__ import annotations

import io
import json

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from mckesson_logging import CorrelationMiddleware, init_telemetry
from mckesson_logging.telemetry import MaskingSpanProcessor, build_tracer_provider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

from .conftest import json_lines

TRACE_ID = "4bf92f3577b34da6a3ce929d0e0e4736"
TRACEPARENT = f"00-{TRACE_ID}-00f067aa0ba902b7-01"


@pytest.fixture
def exporter() -> InMemorySpanExporter:
    return InMemorySpanExporter()


@pytest.fixture
def client(exporter: InMemorySpanExporter, log_output: io.StringIO) -> TestClient:
    provider = build_tracer_provider("test-svc")
    provider.add_span_processor(MaskingSpanProcessor(SimpleSpanProcessor(exporter)))
    app = FastAPI()
    app.add_middleware(CorrelationMiddleware)
    init_telemetry(app, tracer_provider=provider)

    @app.get("/ok")
    async def ok() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/lookup")
    async def lookup() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/health")
    async def health() -> dict[str, str]:
        return {"status": "ok"}

    return TestClient(app, raise_server_exceptions=False)


def test_inbound_traceparent_is_continued(
    client: TestClient, exporter: InMemorySpanExporter
) -> None:
    response = client.get("/ok", headers={"traceparent": TRACEPARENT})
    assert response.headers["x-request-id"] == TRACE_ID
    assert response.headers["traceresponse"].split("-")[1] == TRACE_ID
    assert {format(s.context.trace_id, "032x") for s in exporter.get_finished_spans()} == {TRACE_ID}


def test_a_new_trace_is_started_when_no_traceparent_is_sent(
    client: TestClient, exporter: InMemorySpanExporter
) -> None:
    response = client.get("/ok")
    spans = exporter.get_finished_spans()
    assert spans and response.headers["x-request-id"] == format(spans[0].context.trace_id, "032x")


def test_x_request_id_is_still_honoured_when_tracing_is_on(client: TestClient) -> None:
    response = client.get("/ok", headers={"X-Request-ID": "my-id-9"})
    assert response.headers["x-request-id"] == "my-id-9"


def test_traceresponse_header_is_a_valid_traceparent(client: TestClient) -> None:
    value = client.get("/ok").headers["traceresponse"]
    version, trace_id, span_id, flags = value.split("-")
    assert (version, len(trace_id), len(span_id), len(flags)) == ("00", 32, 16, 2)


def test_log_lines_carry_trace_and_span_ids(log_output: io.StringIO, client: TestClient) -> None:
    client.get("/ok", headers={"traceparent": TRACEPARENT})
    done = next(e for e in json_lines(log_output) if e.get("event") == "request_completed")
    assert done["trace_id"] == TRACE_ID == done["request_id"]
    assert len(str(done["span_id"])) == 16


def test_health_probes_are_not_traced(client: TestClient, exporter: InMemorySpanExporter) -> None:
    client.get("/health")
    assert not exporter.get_finished_spans()


def test_only_health_paths_are_excluded_from_tracing(
    client: TestClient, exporter: InMemorySpanExporter
) -> None:
    """A bare 'health' pattern would also drop e.g. ?archetype=healthcare_network."""
    client.get("/ok?archetype=healthcare_network")
    assert exporter.get_finished_spans()


def test_span_urls_drop_query_strings_and_mask_pii(
    client: TestClient, exporter: InMemorySpanExporter
) -> None:
    client.get("/lookup?email=jane.doe@example.com&token=abc")
    dumped = json.dumps([dict(s.attributes or {}) for s in exporter.get_finished_spans()])
    assert "jane.doe@example.com" not in dumped
    assert "token=abc" not in dumped


def test_exception_events_on_spans_are_masked(exporter: InMemorySpanExporter) -> None:
    provider = build_tracer_provider("t")
    provider.add_span_processor(MaskingSpanProcessor(SimpleSpanProcessor(exporter)))
    with provider.get_tracer("t").start_as_current_span("work") as span:
        span.record_exception(ValueError("no record for jane.doe@example.com"))
    dumped = json.dumps(
        [dict(e.attributes or {}) for s in exporter.get_finished_spans() for e in s.events]
    )
    assert "jane.doe@example.com" not in dumped and "j***@e***.com" in dumped


def test_span_attributes_with_secrets_are_masked(exporter: InMemorySpanExporter) -> None:
    provider = build_tracer_provider("t")
    provider.add_span_processor(MaskingSpanProcessor(SimpleSpanProcessor(exporter)))
    with provider.get_tracer("t").start_as_current_span("db") as span:
        span.set_attribute("db.url", "postgresql://svc:S3cr3tPw@db:5432/x")
    dumped = json.dumps([dict(s.attributes or {}) for s in exporter.get_finished_spans()])
    assert "S3cr3tPw" not in dumped


def test_app_runs_without_an_otlp_endpoint(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("OTEL_EXPORTER_OTLP_ENDPOINT", raising=False)
    app = FastAPI()
    app.add_middleware(CorrelationMiddleware)
    init_telemetry(app)

    @app.get("/ok")
    async def ok() -> dict[str, str]:
        return {"status": "ok"}

    assert TestClient(app).get("/ok").status_code == 200


def test_the_sdk_can_be_disabled(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("OTEL_SDK_DISABLED", "true")
    assert init_telemetry(FastAPI()) is None
