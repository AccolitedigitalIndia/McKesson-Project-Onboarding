"""One error body for every failure: {"code", "message"}. Nothing from SQL or the driver leaks."""

from __future__ import annotations

import logging

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from sqlalchemy.exc import IntegrityError

logger = logging.getLogger("user_service")


class ApiError(Exception):
    def __init__(self, status_code: int, code: str, message: str) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.code = code
        self.message = message


_BY_CONSTRAINT: dict[str, tuple[int, str, str]] = {
    "user_idp_uk": (409, "idp_conflict", "That identity-provider account is already linked"),
    "user_external_email_idx": (
        409,
        "email_conflict",
        "An external user with that email already exists",
    ),
    # A trigger (not a constraint) rejects a tenant of the other type; it reports this name.
    "user_tenant_type_match": (
        422,
        "tenant_mismatch",
        "The tenant does not exist or does not fit the user type",
    ),
    "user_tenant_tenant_fk": (
        422,
        "tenant_mismatch",
        "The tenant does not exist or does not fit the user type",
    ),
    "user_tenant_pair_uk": (409, "already_member", "The user already belongs to that tenant"),
    "user_tenant_created_by_fk": (422, "invalid_actor", "The acting user does not exist"),
    "user_tenant_updated_by_fk": (422, "invalid_actor", "The acting user does not exist"),
    "user_type_ck": (422, "invalid_user", "The user data violates a rule"),
    "user_status_ck": (422, "invalid_user", "The user data violates a rule"),
    "user_idp_pair_ck": (422, "invalid_user", "The user data violates a rule"),
    "user_created_by_fk": (422, "invalid_actor", "The acting user does not exist"),
    "user_updated_by_fk": (422, "invalid_actor", "The acting user does not exist"),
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


def register_error_handlers(app: FastAPI) -> None:
    @app.exception_handler(ApiError)
    async def _api_error(_: Request, exc: ApiError) -> JSONResponse:
        return JSONResponse({"code": exc.code, "message": exc.message}, status_code=exc.status_code)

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
        return JSONResponse(
            {"code": "internal_error", "message": "The request could not be completed"},
            status_code=500,
        )
