"""One error body for every failure: {"code", "message"}. Nothing from SQL or the driver leaks."""

from __future__ import annotations

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from mckesson_logging import get_logger
from sqlalchemy.exc import IntegrityError

log = get_logger(__name__)


class ApiError(Exception):
    def __init__(self, status_code: int, code: str, message: str) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.code = code
        self.message = message


_BY_CONSTRAINT: dict[str, tuple[int, str, str]] = {
    "onboarding_case_tenant_uid_fk": (422, "tenant_not_found", "The tenant does not exist"),
    "onboarding_case_primary_user_uid_fkey": (422, "user_not_found", "The user does not exist"),
    # Two writers reached the same settings version (the save is serialised, so this is the last
    # line
    # of defence), or a held version was released by its author (the table refuses it).
    "onboarding_settings_version_no_uk": (
        409,
        "conflict",
        "The settings changed: read them and retry",
    ),
    "onboarding_settings_one_current_uk": (
        409,
        "conflict",
        "The settings changed: read them and retry",
    ),
    "onboarding_settings_decided_by_ck": (
        409,
        "same_person",
        "A held version is released by a different person than its author",
    ),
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
    log.error("integrity_error_unmapped", constraint=name)
    return ApiError(500, "database_error", "The request could not be completed")


def register_error_handlers(app: FastAPI) -> None:
    @app.exception_handler(ApiError)
    async def _api_error(_: Request, exc: ApiError) -> JSONResponse:
        return JSONResponse({"code": exc.code, "message": exc.message}, status_code=exc.status_code)

    @app.exception_handler(IntegrityError)
    async def _integrity(_: Request, exc: IntegrityError) -> JSONResponse:
        mapped = map_integrity_error(exc)
        if mapped.status_code < 500:
            log.warning("request_refused", code=mapped.code, constraint=_constraint_name(exc))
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
