"""Denied requests: one log line, and the standard envelope next to the old ``detail`` (Epic E5).

A 403 answers ``{"detail": "<as before>", "error": {"code": "access_denied", "message": ...,
"reference": "<request id>"}}``. ``detail`` stays because screens already branch on it (the
staff app tells "no app access", "role pending" and "role not permitted" apart); ``error`` is
what the web app shows, with the reference to quote to support.

Every denial is logged once, as ``access_denied`` with a reason, the method and the route
template: never a token, an email or a body. A guard that already logged the denial with more
detail raises ``AccessDenied(logged=True)``; any other 403 is logged here, so no denial goes
unrecorded. Register once per app: ``register_access_denied_handler(app)``.
"""

from __future__ import annotations

import re
from typing import Any

from starlette.applications import Starlette
from starlette.exceptions import HTTPException
from starlette.requests import Request
from starlette.responses import JSONResponse, Response

from mckesson_logging.config import get_logger
from mckesson_logging.contract import Category, Outcome
from mckesson_logging.errors import ACCESS_DENIED, error_envelope
from mckesson_logging.middleware import LOG_CONTEXT_KEY

_TOKEN = re.compile(r"[a-z][a-z_]{0,63}")  # a short snake_case code, never prose or user data


class AccessDenied(HTTPException):
    """A 403 that knows why. ``logged=True`` says the raiser has already logged it."""

    def __init__(
        self,
        detail: str = "Forbidden",
        *,
        reason: str = "forbidden",
        logged: bool = False,
        headers: dict[str, str] | None = None,
    ) -> None:
        super().__init__(status_code=403, detail=detail, headers=headers)
        self.reason = reason
        self.logged = logged


def _reason(exc: HTTPException) -> str:
    reason = getattr(exc, "reason", None)
    if isinstance(reason, str):
        return reason
    detail = exc.detail
    # The staff app's details (``role_not_permitted``...) are codes and make good reasons.
    return detail if isinstance(detail, str) and _TOKEN.fullmatch(detail) else "forbidden"


def _default(exc: HTTPException) -> Response:
    """What FastAPI answers for any other HTTPException: unchanged."""
    if exc.status_code in (204, 304):  # statuses that carry no body
        return Response(status_code=exc.status_code, headers=exc.headers)
    return JSONResponse({"detail": exc.detail}, status_code=exc.status_code, headers=exc.headers)


async def _handle(request: Request, exc: Exception) -> Response:
    assert isinstance(exc, HTTPException)
    if exc.status_code != 403:
        return _default(exc)
    state: dict[str, Any] = request.scope.get("state") or {}
    if not getattr(exc, "logged", False):
        route = request.scope.get("route")
        # TODO(CM): also send this refusal to CM once that process is defined; the log stays.
        # INFO, not WARNING: a refused request is the system working as designed (MPL-1183).
        get_logger(__name__).bind(**state.get(LOG_CONTEXT_KEY, {})).info(
            "access_denied",
            category=Category.SECURITY,
            outcome=Outcome.DENIED,
            reason=_reason(exc),
            method=request.method,
            route=getattr(route, "path_format", None) or "unmatched",
        )
    body = {"detail": exc.detail, **error_envelope(str(state.get("request_id", "")), ACCESS_DENIED)}
    return JSONResponse(body, status_code=403, headers=exc.headers)


def register_access_denied_handler(app: Starlette) -> None:
    app.add_exception_handler(HTTPException, _handle)
