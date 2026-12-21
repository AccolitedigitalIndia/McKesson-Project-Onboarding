"""Correlation + request logging + unhandled-error middleware (ADR-0005, AC1 and AC2).

Pure ASGI (not ``BaseHTTPMiddleware``) so that:

- the correlation ID is on **every** response, including the 500 built for an unhandled exception;
- the ID is still bound while the exception is logged;
- ``/health`` gets the header too (its success logs are demoted to DEBUG, failures stay visible).

Correlation ID: the W3C ``traceparent`` trace_id when the caller sent one, else a valid
``X-Request-ID``, else a generated UUID. It is bound as ``request_id`` (and ``trace_id`` when from
``traceparent``) and returned as ``x-request-id``.
"""

from __future__ import annotations

import ipaddress
import os
import re
import time
import uuid
from collections.abc import Iterable

import structlog
from opentelemetry import trace
from starlette.datastructures import Headers, MutableHeaders
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from mckesson_logging.config import bind_request_context, clear_request_context, get_logger
from mckesson_logging.contract import Category, Outcome
from mckesson_logging.errors import error_envelope
from mckesson_logging.masking import mask_path

REQUEST_ID_HEADER = "x-request-id"
TRACE_RESPONSE_HEADER = "traceresponse"

# Alnum + dash/underscore, 1-64 chars: prevents header injection and log bloat from upstream values.
_REQUEST_ID_RE = re.compile(r"^[a-zA-Z0-9\-_]{1,64}$")
# W3C traceparent: version-traceid-parentid-flags. All-zero trace/parent IDs are invalid.
_TRACEPARENT_RE = re.compile(r"^[0-9a-f]{2}-([0-9a-f]{32})-([0-9a-f]{16})-[0-9a-f]{2}$")


def _trusted_proxies() -> int:
    """How many proxies between the internet and this process append to ``X-Forwarded-For``.

    ``TRUSTED_PROXY_COUNT`` (default 1, never less than 1): the same setting and rule as the rate
    limiters (``bff-customer`` ``limiter.py``, session-login ``rate_limit.py``).
    """
    try:
        return max(1, int(os.getenv("TRUSTED_PROXY_COUNT", "1")))
    except ValueError:
        return 1


def _parse_ip(text: str) -> str | None:
    """``text`` as an IP address in canonical form, or None. Accepts ``a.b.c.d:port`` and
    ``[v6]:port`` (some proxies append the source port). Anything else is refused: the value
    comes from a header, and only a real address may reach a log line."""
    candidate = text.strip()
    if candidate.startswith("[") and "]" in candidate:  # [v6] or [v6]:port
        candidate = candidate[1 : candidate.index("]")]
    elif candidate.count(":") == 1:  # v4:port (a bare v6 has more than one colon)
        candidate = candidate.split(":", 1)[0]
    try:
        return str(ipaddress.ip_address(candidate))
    except ValueError:
        return None


def client_ip(headers: Headers, scope: Scope, trusted_proxies: int = 1) -> str | None:
    """Where a request came from: the entry the trusted proxy appended to ``X-Forwarded-For``
    (the ``trusted_proxies``-th from the right, so a client cannot choose it), else the TCP peer.

    None when there is no address that parses. An entry that does not parse is not replaced by
    another one from the header (they are client-chosen); only the TCP peer is the fallback.
    """
    forwarded = headers.get("x-forwarded-for")
    if forwarded:
        parts = [p.strip() for p in forwarded.split(",") if p.strip()]
        if len(parts) >= trusted_proxies:
            address = _parse_ip(parts[-trusted_proxies])
            if address is not None:
                return address
    peer = scope.get("client")
    if peer and peer[0]:
        return _parse_ip(str(peer[0]))
    return None


def _request_outcome(status_code: int) -> Outcome:
    if status_code >= 500:
        return Outcome.FAILURE
    if status_code in (401, 403):
        return Outcome.DENIED
    return Outcome.REJECTED if status_code >= 400 else Outcome.SUCCESS


def correlation_headers() -> dict[str, str]:
    """`X-Request-ID` for an outbound call, from the correlation ID bound to this request.

    Add it to every call to another OnBoard service so one request can be followed across
    services by its ID (the receiving side's `CorrelationMiddleware` adopts it). Empty outside a
    request. The bound value was validated on the way in, so it is safe to send as a header.
    """
    request_id = structlog.contextvars.get_contextvars().get("request_id")
    return {REQUEST_ID_HEADER: request_id} if isinstance(request_id, str) and request_id else {}


def resolve_correlation(headers: Headers) -> tuple[str, str | None]:
    """Return ``(request_id, trace_id)``.

    request_id: a valid inbound ``traceparent`` trace_id, else a valid ``X-Request-ID``, else the
    active span trace_id, else a generated UUID. trace_id: the active OpenTelemetry span (the OTel
    ASGI middleware already continued any inbound traceparent), else the traceparent, else None.
    """
    span_ctx = trace.get_current_span().get_span_context()
    span_trace_id = format(span_ctx.trace_id, "032x") if span_ctx.is_valid else None
    match = _TRACEPARENT_RE.fullmatch(headers.get("traceparent", "").strip().lower())
    if match and match.group(1) != "0" * 32 and match.group(2) != "0" * 16:
        return match.group(1), span_trace_id or match.group(1)
    raw_id = headers.get(REQUEST_ID_HEADER, "")
    if _REQUEST_ID_RE.fullmatch(raw_id):
        return raw_id, span_trace_id
    if span_trace_id:
        return span_trace_id, span_trace_id
    return str(uuid.uuid4()), None


LOG_CONTEXT_KEY = "log_context"


def bind_user_context(scope: Scope, **fields: object) -> None:
    """Attach per-request fields (`idp_user_id`, `tenant_id`) to the log lines of this request.

    Call from an auth dependency. Fields are stored in the ASGI scope as well as the contextvar:
    inner middleware such as SlowAPI's `BaseHTTPMiddleware` runs the route in a child task, so a
    contextvar set there never reaches this middleware's own `unhandled_exception` and
    `request_completed` lines, but a dict held in the shared scope does.
    """
    fields = {k: v for k, v in fields.items() if v}
    bind_request_context(**fields)
    holder = scope.get("state", {}).get(LOG_CONTEXT_KEY)
    if holder is not None:
        holder.update(fields)


class CorrelationMiddleware:
    """Bind request context, echo the correlation header, log requests, catch unhandled errors."""

    def __init__(self, app: ASGIApp, quiet_paths: Iterable[str] = ("/health", "/healthz")) -> None:
        self.app = app
        self._quiet_paths = frozenset(quiet_paths)
        self._trusted_proxies = _trusted_proxies()
        # Resolved lazily-safe: structlog loggers are proxies, configure_logging() may run later.
        self._logger = get_logger(__name__)

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        headers = Headers(scope=scope)
        request_id, trace_id = resolve_correlation(headers)
        context = {
            "request_id": request_id,
            "method": scope["method"],
            "path": mask_path(scope["path"]),
        }
        if trace_id:
            context["trace_id"] = trace_id
        origin = client_ip(headers, scope, self._trusted_proxies)
        if origin:
            context["client_ip"] = origin  # on every line of this request, like request_id
        bind_request_context(**context)
        scope.setdefault("state", {})["request_id"] = request_id
        user_context: dict[str, object] = {}
        scope["state"][LOG_CONTEXT_KEY] = user_context

        status_code = 500
        started = False

        async def send_with_id(message: Message) -> None:
            nonlocal status_code, started
            if message["type"] == "http.response.start":
                started = True
                status_code = message["status"]
                message.setdefault("headers", [])
                out_headers = MutableHeaders(scope=message)
                out_headers[REQUEST_ID_HEADER] = request_id
                span_ctx = trace.get_current_span().get_span_context()
                if span_ctx.is_valid:
                    out_headers[TRACE_RESPONSE_HEADER] = (
                        f"00-{span_ctx.trace_id:032x}-{span_ctx.span_id:016x}-{int(span_ctx.trace_flags):02x}"
                    )
            await send(message)

        start = time.monotonic()
        try:
            await self.app(scope, receive, send_with_id)
        except Exception:
            self._logger.bind(**user_context).exception(
                "unhandled_exception", category=Category.ERROR, outcome=Outcome.FAILURE
            )
            if started:
                raise  # response already partially sent; nothing safe to send
            status_code = 500
            response = JSONResponse(error_envelope(request_id), status_code=500)
            await response(scope, receive, send_with_id)
        finally:
            quiet = scope["path"] in self._quiet_paths and status_code < 400
            bound = self._logger.bind(**user_context)
            log = bound.debug if quiet else bound.info
            log(
                "request_completed",
                category=Category.REQUEST,
                outcome=_request_outcome(status_code),
                status_code=status_code,
                duration_ms=round((time.monotonic() - start) * 1000, 2),
            )
            clear_request_context()
