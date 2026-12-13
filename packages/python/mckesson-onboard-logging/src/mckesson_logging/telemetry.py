"""OpenTelemetry setup (ADR-0005): traces with W3C Trace Context, OTLP export by configuration.

- ``init_telemetry`` always installs a tracer provider so ``trace_id`` / ``span_id`` exist in logs
  and responses. Spans are exported only when ``OTEL_EXPORTER_OTLP_ENDPOINT`` is set; with no
  endpoint (local dev, CI) the app runs normally and exports nothing.
- Standard OTel env vars apply: ``OTEL_EXPORTER_OTLP_ENDPOINT`` / ``_HEADERS``,
  ``OTEL_SERVICE_NAME``
  (falls back to ``SERVICE_NAME``), ``OTEL_TRACES_SAMPLER``, ``OTEL_SDK_DISABLED``.
- Application code depends on the OpenTelemetry API only. The sink (Dynatrace or other) is config.
- Every span is masked (``MaskingSpanProcessor``) before it reaches an exporter: query strings are
  dropped from URLs and PII patterns are masked in all string attributes and event attributes.
"""

from __future__ import annotations

import os
from typing import Any
from urllib.parse import urlsplit, urlunsplit

from opentelemetry import trace
from opentelemetry.sdk.resources import SERVICE_NAME, Resource
from opentelemetry.sdk.trace import ReadableSpan, SpanProcessor, TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor, SpanExporter

from mckesson_logging.masking import mask_text

_URL_ATTRS = frozenset({"http.url", "url.full", "http.target", "url.query"})
# Regexes are searched against the full URL, so anchor on the path: a bare "health" would also match
# e.g. `?archetype=healthcare_network` and silently drop tracing for those requests.
_EXCLUDED_URLS = r"/health/?$,/healthz/?$"

_initialised = False


def _mask_value(key: str, value: Any) -> Any:
    if key in _URL_ATTRS and isinstance(value, str):
        if key == "url.query":
            return "[REDACTED]"
        parts = urlsplit(value)
        value = urlunsplit((parts.scheme, parts.netloc, parts.path, "", ""))
    if isinstance(value, str):
        return mask_text(value)
    if isinstance(value, (list, tuple)):
        return type(value)(mask_text(v) if isinstance(v, str) else v for v in value)
    return value


def _mask_attributes(attributes: Any) -> dict[str, Any]:
    return {k: _mask_value(k, v) for k, v in (attributes or {}).items()}


def mask_span(span: ReadableSpan) -> ReadableSpan:
    """Return a copy of ``span`` with URL query strings dropped and PII masked."""
    events = tuple(
        type(event)(
            event.name,
            _mask_attributes(event.attributes),
            event.timestamp,
        )
        for event in span.events
    )
    return ReadableSpan(
        name=span.name,
        context=span.context,
        parent=span.parent,
        resource=span.resource,
        attributes=_mask_attributes(span.attributes),
        events=events,
        links=span.links,
        kind=span.kind,
        status=span.status,
        start_time=span.start_time,
        end_time=span.end_time,
        instrumentation_scope=span.instrumentation_scope,
    )


class MaskingSpanProcessor(SpanProcessor):
    """Mask every finished span, then hand it to the wrapped processor (e.g. the OTLP batcher)."""

    def __init__(self, inner: SpanProcessor) -> None:
        self._inner = inner

    def on_start(self, span: Any, parent_context: Any = None) -> None:
        self._inner.on_start(span, parent_context)

    def on_end(self, span: ReadableSpan) -> None:
        self._inner.on_end(mask_span(span))

    def shutdown(self) -> None:
        self._inner.shutdown()

    def force_flush(self, timeout_millis: int = 30000) -> bool:
        return self._inner.force_flush(timeout_millis)


def build_tracer_provider(
    service_name: str | None = None, exporter: SpanExporter | None = None
) -> TracerProvider:
    """Create a provider. ``exporter`` defaults to OTLP/HTTP when an endpoint is configured."""
    name = service_name or os.getenv("OTEL_SERVICE_NAME") or os.getenv("SERVICE_NAME", "api")
    resource = Resource.create(
        {
            SERVICE_NAME: name,
            "service.version": os.getenv("APP_VERSION", "0.1.0"),
            "deployment.environment": os.getenv("ENVIRONMENT", "unknown"),
        }
    )
    provider = TracerProvider(resource=resource)
    if exporter is None and os.getenv("OTEL_EXPORTER_OTLP_ENDPOINT"):
        from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter

        exporter = OTLPSpanExporter()
    if exporter is not None:
        provider.add_span_processor(MaskingSpanProcessor(BatchSpanProcessor(exporter)))
    return provider


def init_telemetry(
    app: Any | None = None,
    *,
    service_name: str | None = None,
    sqlalchemy: bool = False,
    tracer_provider: TracerProvider | None = None,
) -> TracerProvider | None:
    """Initialise tracing once per process; instrument FastAPI, httpx and optionally SQLAlchemy.

    Call after the app's other middleware is added, so the OTel middleware is outermost and a span
    is active when ``CorrelationMiddleware`` runs. Returns None when ``OTEL_SDK_DISABLED=true``.
    """
    global _initialised
    if os.getenv("OTEL_SDK_DISABLED", "false").lower() == "true":
        return None

    provider = tracer_provider or build_tracer_provider(service_name)
    if not _initialised:
        trace.set_tracer_provider(provider)
        from opentelemetry.instrumentation.httpx import HTTPXClientInstrumentor

        HTTPXClientInstrumentor().instrument(tracer_provider=provider)
        if sqlalchemy:
            from opentelemetry.instrumentation.sqlalchemy import SQLAlchemyInstrumentor

            # The instrumentor's declared range stops below SQLAlchemy 2.1 (what the lockfile pins);
            # it works there (verified with spans), so skip its version gate instead of silently
            # losing DB spans. Revisit when the instrumentation package widens its range.
            SQLAlchemyInstrumentor().instrument(tracer_provider=provider, skip_dep_check=True)
        _initialised = True

    if app is not None:
        from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor

        FastAPIInstrumentor.instrument_app(
            app, tracer_provider=provider, excluded_urls=_EXCLUDED_URLS
        )
    return provider
