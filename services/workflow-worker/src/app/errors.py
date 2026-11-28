"""One error body for every handled failure: the standard envelope of ADR-0005.

``{"error": {"code", "message", "reference"}}``. The reference is the request id, which is also
the ``x-request-id`` header and the correlation id on every log line. Unhandled errors are not
caught here: the correlation middleware logs ``unhandled_exception`` and returns the same envelope
with ``internal_error``. Messages are fixed per code and never echo the payload.
"""

from __future__ import annotations

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse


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
        # Field names only: the submitted values are never echoed back.
        fields = sorted(
            {".".join(str(p) for p in e["loc"][1:]) or str(e["loc"][0]) for e in exc.errors()}
        )
        return JSONResponse(
            envelope(request, "validation_error", f"Invalid request: {', '.join(fields)}"),
            status_code=422,
        )
