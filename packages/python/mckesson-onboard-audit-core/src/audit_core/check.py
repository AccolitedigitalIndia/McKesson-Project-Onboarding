"""Start-up check: an audited route must also be declared for authorization."""

from __future__ import annotations

from fastapi import FastAPI
from fastapi.routing import APIRoute

from audit_core.decorator import SPEC_ATTRIBUTE


class AuditConfigError(RuntimeError):
    """An ``@audited`` route has no authorization declaration."""


def assert_audited_routes_declared(app: FastAPI) -> None:
    """Refuse to start when an ``@audited`` route has no ``@requires`` / ``@trusted_service_for`` /
    ... declaration: the audit takes who is calling from the interceptor, and an undeclared route
    would be refused (403) at run time anyway; failing at start-up says so before a request does."""
    missing = [
        f"{sorted(route.methods or ())} {route.path}"
        for route in app.routes
        if isinstance(route, APIRoute)
        and hasattr(route.endpoint, SPEC_ATTRIBUTE)
        and getattr(route.endpoint, "__authz_declaration__", None) is None
    ]
    if missing:
        raise AuditConfigError(
            "audited routes with no authorization declaration: " + ", ".join(missing)
        )
