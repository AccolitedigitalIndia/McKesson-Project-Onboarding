"""Service errors, and the one error body of ADR-0005.

Every handled failure answers ``{"error": {"code", "message", "reference", "issues"}}``. The
reference is the request id (also the ``x-request-id`` header and the correlation id on every log
line). ``issues`` lists the problems in a rule file in plain language and is empty otherwise.
Unhandled errors are not caught here: the correlation middleware logs ``unhandled_exception`` and
returns the standard envelope. Messages never echo the request body.
"""

from __future__ import annotations

from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from mckesson_logging import get_logger

log = get_logger(__name__)


class ServiceError(Exception):
    status_code = 400
    code = "error"

    def __init__(self, message: str, issues: list[dict[str, Any]] | None = None):
        super().__init__(message)
        self.message = message
        self.issues = issues or []


class BadRequest(ServiceError):
    status_code, code = 400, "bad_request"


class Unauthorized(ServiceError):
    status_code, code = 401, "unauthorized"


class NotFound(ServiceError):
    status_code, code = 404, "not_found"


class Conflict(ServiceError):
    """Wrong status for this action, duplicate id, and similar."""

    status_code, code = 409, "conflict"


class Forbidden(ServiceError):
    status_code, code = 403, "forbidden"


class ValidationFailed(ServiceError):
    """The rule text has errors. `issues` lists them in plain language."""

    status_code, code = 422, "validation_failed"


class Unavailable(ServiceError):
    status_code, code = 503, "unavailable"


def envelope(
    request: Request, code: str, message: str, issues: list[dict[str, Any]] | None = None
) -> dict[str, dict[str, Any]]:
    reference = str(getattr(request.state, "request_id", ""))
    return {
        "error": {"code": code, "message": message, "reference": reference, "issues": issues or []}
    }


def register_error_handlers(app: FastAPI) -> None:
    @app.exception_handler(ServiceError)
    async def _service_error(request: Request, exc: ServiceError) -> JSONResponse:
        if exc.status_code >= 500:
            log.error("request_failed", code=exc.code, status=exc.status_code)
        return JSONResponse(
            envelope(request, exc.code, exc.message, exc.issues), status_code=exc.status_code
        )

    @app.exception_handler(RequestValidationError)
    async def _validation(request: Request, exc: RequestValidationError) -> JSONResponse:
        # The field and the rule it broke; the submitted values are never echoed back.
        fields = sorted(
            {".".join(str(p) for p in e["loc"][1:]) or str(e["loc"][0]) for e in exc.errors()}
        )
        return JSONResponse(
            envelope(request, "validation_error", f"Invalid request: {', '.join(fields)}"),
            status_code=422,
        )
