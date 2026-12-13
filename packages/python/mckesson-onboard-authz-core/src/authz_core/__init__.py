"""Route authorization for the McKesson backends: declarations, one interceptor, start-up audit.

Free of sessions, cookies and tokens: each service supplies a ``CallerResolver``.
"""

from authz_core.audit import AuthzConfigError, assert_routes_declared, mark_public
from authz_core.declarations import (
    Declaration,
    authenticated,
    declaration_of,
    public,
    requires,
    requires_any,
    trusted_service,
    trusted_service_for,
)
from authz_core.interceptor import Interceptor, get_caller
from authz_core.sources import CallerResolver, DbPermissionSource, PermissionSource
from authz_core.types import Caller

__all__ = [
    "AuthzConfigError",
    "Caller",
    "CallerResolver",
    "DbPermissionSource",
    "Declaration",
    "Interceptor",
    "PermissionSource",
    "assert_routes_declared",
    "authenticated",
    "declaration_of",
    "get_caller",
    "mark_public",
    "public",
    "requires",
    "requires_any",
    "trusted_service",
    "trusted_service_for",
]
