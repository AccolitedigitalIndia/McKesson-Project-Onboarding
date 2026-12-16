"""One error body for every failure: {"code", "message"}. Nothing from SQL or the driver leaks."""

from __future__ import annotations

import logging

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from sqlalchemy.exc import IntegrityError
from starlette.types import ASGIApp, Message, Receive, Scope, Send

logger = logging.getLogger("case_service")


class ApiError(Exception):
    def __init__(self, status_code: int, code: str, message: str) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.code = code
        self.message = message


_BY_CONSTRAINT: dict[str, tuple[int, str, str]] = {
    "onboarding_case_tenant_uid_fk": (422, "tenant_not_found", "The tenant does not exist"),
    "onboarding_case_primary_user_uid_fkey": (422, "user_not_found", "The user does not exist"),
}


def _constraint_name(exc: IntegrityError) -> str | None:
    # With asyncpg the name is on the driver exception, which SQLAlchemy wraps.
    cause: BaseException | None = exc.orig
    for _ in range(3):
        name = getattr(cause, "constraint_name", None)
        if isinstance(name, str):
            return name
        cause = getattr(cause, "__cause__", None)
    return None


def map_integrity_error(exc: IntegrityError) -> ApiError:
    name = _constraint_name(exc)
    if name in _BY_CONSTRAINT:
        status, code, message = _BY_CONSTRAINT[name]
        return ApiError(status, code, message)
    # Constraint name only: the message and parameters hold emails and names.
    logger.error("unmapped integrity error, constraint=%s", name)
    return ApiError(500, "database_error", "The request could not be completed")


_UNEXPECTED_BODY = {"code": "internal_error", "message": "The request could not be completed"}


class UnexpectedErrorMiddleware:
    """Answers an unhandled error with this service's own 500 body.

    It sits INSIDE the correlation middleware, which would otherwise turn the error into its
    standard envelope: callers keep the ``{"code", "message"}`` body, and the response still
    carries ``x-request-id`` because the correlation middleware adds it on the way out.
    """

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        started = False

        async def tracking_send(message: Message) -> None:
            nonlocal started
            started = started or message["type"] == "http.response.start"
            await send(message)

        try:
            await self.app(scope, receive, tracking_send)
        except Exception as exc:
            if started:
                raise  # part of a response is already out: nothing safe to send
            # Type only, never the message (it can carry personal data).
            logger.error("unhandled %s", type(exc).__name__)
            await JSONResponse(_UNEXPECTED_BODY, status_code=500)(scope, receive, send)


def register_error_handlers(app: FastAPI) -> None:
    app.add_middleware(UnexpectedErrorMiddleware)  # innermost: added before the correlation one

    @app.exception_handler(ApiError)
    async def _api_error(_: Request, exc: ApiError) -> JSONResponse:
        return JSONResponse({"code": exc.code, "message": exc.message}, status_code=exc.status_code)

    @app.exception_handler(IntegrityError)
    async def _integrity(_: Request, exc: IntegrityError) -> JSONResponse:
        mapped = map_integrity_error(exc)
        return JSONResponse(
            {"code": mapped.code, "message": mapped.message}, status_code=mapped.status_code
        )

    @app.exception_handler(RequestValidationError)
    async def _validation(_: Request, exc: RequestValidationError) -> JSONResponse:
        # Field names only: the submitted values (emails, names) are never echoed back.
        fields = sorted(
            {".".join(str(p) for p in e["loc"][1:]) or str(e["loc"][0]) for e in exc.errors()}
        )
        return JSONResponse(
            {"code": "validation_error", "message": f"Invalid request: {', '.join(fields)}"},
            status_code=422,
        )

    @app.exception_handler(Exception)
    async def _unexpected(_: Request, exc: Exception) -> JSONResponse:
        # Type only, never the message (it can carry personal data).
        logger.error("unhandled %s", type(exc).__name__)
        return JSONResponse(_UNEXPECTED_BODY, status_code=500)
