"""Request-scoped structured logging middleware.

Based on starter-framework #24. Binds request context into structlog
contextvars and logs each request/response pair with timing.
"""

from __future__ import annotations

import re
import time
import uuid

from app.logging import bind_request_context, clear_request_context, get_logger
from starlette.middleware.base import BaseHTTPMiddleware, RequestResponseEndpoint
from starlette.requests import Request
from starlette.responses import Response
from starlette.types import ASGIApp

_SKIP_LOG_PATHS = {"/health", "/healthz"}

# Safe request-id pattern: alnum + dash/underscore, 1-64 chars.
# Prevents header injection (CRLF) and log-bloat via unbounded upstream values.
_REQUEST_ID_RE = re.compile(r"^[a-zA-Z0-9\-_]{1,64}$")


class StructlogContextMiddleware(BaseHTTPMiddleware):
    """Bind request context into structlog and log request/response pairs.

    Reads X-Request-ID from upstream proxies if present; otherwise generates
    a UUID v4.
    """

    def __init__(self, app: ASGIApp) -> None:
        super().__init__(app)
        # Resolve the logger at middleware-instantiation time (after
        # configure_logging has run) rather than at module import time.
        self._logger = get_logger(__name__)

    async def dispatch(self, request: Request, call_next: RequestResponseEndpoint) -> Response:
        if request.url.path in _SKIP_LOG_PATHS:
            # Safe to skip both bind and clear: skipped paths run before
            # anything else binds context. Re-evaluate if the set broadens.
            return await call_next(request)

        raw_id = request.headers.get("x-request-id", "")
        request_id = raw_id if _REQUEST_ID_RE.fullmatch(raw_id) else str(uuid.uuid4())

        bind_request_context(
            request_id=request_id,
            method=request.method,
            path=request.url.path,
        )

        start = time.monotonic()
        status_code = 500
        try:
            response = await call_next(request)
            status_code = response.status_code
            response.headers["x-request-id"] = request_id
            return response
        except Exception:
            self._logger.exception("request_failed")
            raise
        finally:
            duration_ms = round((time.monotonic() - start) * 1000, 2)
            self._logger.info(
                "request_completed",
                status_code=status_code,
                duration_ms=duration_ms,
            )
            clear_request_context()
