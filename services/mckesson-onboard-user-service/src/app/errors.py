"""One error body for every failure: {"code", "message"}. Nothing from SQL or the driver leaks."""

from __future__ import annotations

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from mckesson_logging import get_logger
from sqlalchemy.exc import DBAPIError, IntegrityError

log = get_logger(__name__)


class LastTenantError(Exception):
    """A user must keep at least one tenant."""


class RoleHasNoPermissionsError(Exception):
    """A role is given to staff only if it carries at least one active permission (AC6)."""


class InactiveDaysRequiredError(Exception):
    """No ``days`` was given and no default window is configured (``INACTIVE_USER_DAYS``)."""


class ApiError(Exception):
    def __init__(self, status_code: int, code: str, message: str) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.code = code
        self.message = message


_BY_CONSTRAINT: dict[str, tuple[int, str, str]] = {
    "user_external_email_idx": (
        409,
        "email_conflict",
        "An external user with that email already exists",
    ),
    "user_addon_info_okta_user_id_idx": (
        409,
        "okta_id_conflict",
        "That Okta account is already linked to another user",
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
    "user_internal_email_idx": (
        409,
        "email_conflict",
        "An internal user with that email already exists",
    ),
    "auth_group_name_uk": (
        409,
        "name_conflict",
        "A role with that name already exists (it may be deactivated: reactivate it instead)",
    ),
    "auth_permission_code_uk": (
        409,
        "code_conflict",
        "A permission with that code already exists (it may be deactivated: reactivate it instead)",
    ),
    "auth_group_permission_pair_uk": (
        409,
        "already_mapped",
        "The role already carries that permission",
    ),
    "auth_group_permission_permission_fk": (422, "permission_not_found", "No such permission"),
    "user_group_triple_uk": (
        409,
        "already_assigned",
        "The user already has that role in that tenant",
    ),
    "user_group_user_fk": (
        422,
        "not_staff",
        "The user does not exist, or its type does not match the role's type "
        "(staff hold internal roles, customer contacts external ones)",
    ),
    "user_group_membership_fk": (422, "not_a_member", "The user does not belong to that tenant"),
    "user_group_group_fk": (422, "role_not_found", "No such role"),
    "user_group_role_fk": (
        422,
        "role_not_for_staff",
        "That role is for customer contacts and cannot be given to staff",
    ),
    "user_group_created_by_fk": (422, "invalid_actor", "The acting user does not exist"),
    "user_group_updated_by_fk": (422, "invalid_actor", "The acting user does not exist"),
    "auth_group_created_by_fk": (422, "invalid_actor", "The acting user does not exist"),
    "auth_group_updated_by_fk": (422, "invalid_actor", "The acting user does not exist"),
    "auth_permission_created_by_fk": (422, "invalid_actor", "The acting user does not exist"),
    "auth_permission_updated_by_fk": (422, "invalid_actor", "The acting user does not exist"),
    "auth_group_permission_created_by_fk": (422, "invalid_actor", "The acting user does not exist"),
    "auth_group_permission_updated_by_fk": (422, "invalid_actor", "The acting user does not exist"),
    "user_type_ck": (422, "invalid_user", "The user data violates a rule"),
    "user_status_ck": (422, "invalid_user", "The user data violates a rule"),
    "user_created_by_fk": (422, "invalid_actor", "The acting user does not exist"),
    "user_updated_by_fk": (422, "invalid_actor", "The acting user does not exist"),
    "tenant_created_by_fk": (422, "actor_not_found", "The acting user does not exist"),
    "tenant_updated_by_fk": (422, "actor_not_found", "The acting user does not exist"),
    "tenant_id_created_by_fk": (422, "actor_not_found", "The acting user does not exist"),
    "tenant_id_updated_by_fk": (422, "actor_not_found", "The acting user does not exist"),
    "user_addon_info_created_by_fk": (422, "actor_not_found", "The acting user does not exist"),
    "user_addon_info_updated_by_fk": (422, "actor_not_found", "The acting user does not exist"),
}

# The audit columns (created_by / updated_by) of the rows the tenant and primary-contact routes
# write: X-Actor-Uid is written to them, so a UUID that is no user violates one of these.
ACTOR_FOREIGN_KEYS = frozenset(
    {
        "tenant_created_by_fk",
        "tenant_updated_by_fk",
        "tenant_id_created_by_fk",
        "tenant_id_updated_by_fk",
        "user_created_by_fk",
        "user_updated_by_fk",
        "user_addon_info_created_by_fk",
        "user_addon_info_updated_by_fk",
        "user_tenant_created_by_fk",
        "user_tenant_updated_by_fk",
    }
)


def _constraint_name(exc: IntegrityError) -> str | None:
    # With asyncpg the name is on the driver exception, which SQLAlchemy wraps.
    cause: BaseException | None = exc.orig
    for _ in range(3):
        name = getattr(cause, "constraint_name", None)
        if isinstance(name, str):
            return name
        cause = getattr(cause, "__cause__", None)
    return None


def constraint_name(exc: IntegrityError) -> str | None:
    """The name of the violated constraint, or None when the driver did not report one."""
    return _constraint_name(exc)


def actor_not_found_error(exc: IntegrityError) -> ApiError | None:
    """422 `actor_not_found` when the violation is an audit-column foreign key (the X-Actor-Uid
    names no user); None for any other violation, which the caller handles or re-raises."""
    name = _constraint_name(exc)
    if name not in ACTOR_FOREIGN_KEYS:
        return None
    log.warning("actor_not_found", constraint=name)
    return ApiError(422, "actor_not_found", "The acting user does not exist")


def map_integrity_error(exc: IntegrityError) -> ApiError:
    name = _constraint_name(exc)
    if name in _BY_CONSTRAINT:
        status, code, message = _BY_CONSTRAINT[name]
        return ApiError(status, code, message)
    # Constraint name only: the message and parameters hold emails and names.
    log.error("integrity_error_unmapped", constraint=name)
    return ApiError(500, "database_error", "The request could not be completed")


_RETRYABLE_SQLSTATES = {"40P01", "40001"}  # deadlock detected, serialization failure
_RETRY_BODY = {
    "code": "retry",
    "message": "The change collided with another one at the same moment; send it again",
}


def is_retryable(exc: DBAPIError) -> bool:
    """True when Postgres aborted this transaction only because of a collision with another one."""
    cause: BaseException | None = exc.orig
    for _ in range(3):
        code = getattr(cause, "sqlstate", None) or getattr(cause, "pgcode", None)
        if isinstance(code, str):
            return code in _RETRYABLE_SQLSTATES
        cause = getattr(cause, "__cause__", None)
    return False


def register_error_handlers(app: FastAPI) -> None:
    @app.exception_handler(ApiError)
    async def _api_error(_: Request, exc: ApiError) -> JSONResponse:
        return JSONResponse({"code": exc.code, "message": exc.message}, status_code=exc.status_code)

    @app.exception_handler(DBAPIError)
    async def _database_error(_: Request, exc: DBAPIError) -> JSONResponse:
        if is_retryable(exc):
            # The database rolled the transaction back: nothing was saved, so a repeat is safe.
            log.warning("access_deadlock_retried")
            return JSONResponse(_RETRY_BODY, status_code=409)
        raise exc  # any other database error: the correlation middleware logs and answers it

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
