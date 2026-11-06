"""Service errors. Each carries an HTTP status and a stable code the callers can rely on."""

from __future__ import annotations

from typing import Any


class ServiceError(Exception):
    status_code = 400
    code = "error"

    def __init__(self, message: str, issues: list[dict[str, Any]] | None = None):
        super().__init__(message)
        self.message = message
        self.issues = issues or []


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
