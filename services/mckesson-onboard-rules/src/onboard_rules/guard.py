"""The route guard of this service: deny by default, on every route (the shared interceptor).

Every route declares who may call it (``authz_core``, ADR-0007):

* ``@public``: health only.
* ``@trusted_service_for``: every other route, naming the callers it admits
  (``onboard_rules.callers``). The service has no sign-in of its own: each caller (the MCP server,
  the staff BFF) holds its own key and sends it as ``X-Service-Token``; the key says who is
  calling, so one taken from a caller opens only that caller's routes (403 ``service_not_allowed``).
  The caller has already signed the person in and sends their user uid in ``X-Actor-Uid``; the
  person's permissions are read from the database on every call (``onboard_rules.deps``). No role
  is ever read from a header.

A route that declares nothing is refused (403) and the service does not start
(``authz_core.assert_routes_declared``). With no key configured nothing can prove a caller, so
every trusted call is refused (401).
"""

from __future__ import annotations

import hmac
from dataclasses import replace

from authz_core import Caller, Interceptor
from fastapi import Request
from mckesson_logging import AccessDenied, get_logger

from .errors import Unauthorized

log = get_logger(__name__)

TRUSTED_CALLER = Caller(
    user_uid=None,
    user_type=None,
    tenant_uids=frozenset(),
    session_uid=None,
    idp_user_id=None,
    trusted_service=True,
)


class ServiceTokenResolver:
    """Who is calling: the holder of the service key. The comparison is constant-time."""

    async def resolve(self, request: Request, *, trusted_only: bool) -> Caller:
        route = getattr(request.scope.get("route"), "path_format", None) or "unmatched"
        if not trusted_only:
            # No route of this service is for a signed-in user: never an allow.
            log.error(
                "access_denied",
                category="security",
                outcome="failure",
                reason="user_route_not_supported",
                route=route,
            )
            raise AccessDenied(logged=True)
        expected: dict[str, str] = request.app.state.service_tokens
        if not expected:
            log.error(
                "auth_refused",
                category="security",
                outcome="failure",
                reason="service_token_unconfigured",
                route=route,
            )
            raise Unauthorized("A valid service token is required")
        presented = request.headers.get("x-service-token")
        # Every key is compared, with no early exit, so the time says nothing about which was close.
        caller: str | None = None
        for name, key in expected.items():
            if presented is not None and hmac.compare_digest(presented.encode(), key.encode()):
                caller = name
        if caller is None:
            log.info(
                "auth_refused",
                category="security",
                outcome="denied",
                reason="service_token_missing" if presented is None else "service_token_rejected",
                route=route,
                method=request.method,
            )
            raise Unauthorized("A valid service token is required")
        return replace(TRUSTED_CALLER, service_name=caller)


class NoUserPermissions:
    """No route is for a signed-in user, so there is no permission to read here (never reached)."""

    async def codes_for(self, caller: Caller) -> frozenset[str] | None:
        return None


def build_interceptor() -> Interceptor:
    return Interceptor(ServiceTokenResolver(), NoUserPermissions())
