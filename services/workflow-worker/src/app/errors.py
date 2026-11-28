"""One error body for every handled failure: the standard envelope of ADR-0005.

``{"error": {"code", "message", "reference"}}``. The reference is the request id, which is also
the ``x-request-id`` header and the correlation id on every log line. Unhandled errors are not
caught here: the correlation middleware logs ``unhandled_exception`` and returns the same envelope
with ``internal_error``. Messages are fixed per code and never echo the payload.
"""

from __future__ import annotations

from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse


def _rule(error: dict[str, Any]) -> str | None:
    """Which rule a field broke, for the message: the rule, never the submitted value."""
    kind = error.get("type")
    ctx = error.get("ctx") or {}
    if kind == "string_pattern_mismatch":
        return f"must match {ctx.get('pattern')}"
    if kind == "string_too_short":
        return f"at least {ctx.get('min_length')} characters"
    if kind == "string_too_long":
        return f"at most {ctx.get('max_length')} characters"
    if kind == "missing":
        return "is required"
    if kind == "extra_forbidden":
        return "is not allowed"
    if kind == "value_error":  # our own validators: they name keys and rules, not values
        return str(error.get("msg", "")).removeprefix("Value error, ") or None
    return None


class ApiError(Exception):
    def __init__(self, status_code: int, code: str, message: str) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.code = code
        self.message = message


def envelope(request: Request, code: str, message: str) -> dict[str, dict[str, str]]:
    reference = str(getattr(request.state, "request_id", ""))
    return {"error": {"code": code, "message": message, "reference": reference}}


def register_error_handlers(app: FastAPI) -> None:
    @app.exception_handler(ApiError)
    async def _api_error(request: Request, exc: ApiError) -> JSONResponse:
        return JSONResponse(envelope(request, exc.code, exc.message), status_code=exc.status_code)

    @app.exception_handler(RequestValidationError)
    async def _validation(request: Request, exc: RequestValidationError) -> JSONResponse:
        # The field and the rule it broke; the submitted values are never echoed back.
        rules: dict[str, list[str]] = {}
        for e in exc.errors():
            field = ".".join(str(p) for p in e["loc"][1:]) or str(e["loc"][0])
            rule = _rule(e)
            rules.setdefault(field, [])
            if rule and rule not in rules[field]:
                rules[field].append(rule)
        described = [
            f"{field} ({'; '.join(found)})" if found else field
            for field, found in sorted(rules.items())
        ]
        return JSONResponse(
            envelope(request, "validation_error", f"Invalid request: {', '.join(described)}"),
            status_code=422,
        )
