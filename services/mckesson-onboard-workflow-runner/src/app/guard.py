"""The route guard of this service: deny by default, on every route (the shared interceptor).

Every route declares who may call it (``authz_core``, ADR-0007):

* ``@public``: health, readiness and the Runner page (the page holds no secret; its APIs need the
  token).
* ``@trusted_service_for``: every other route, naming the callers it admits (``app.callers``). The
  worker has no sign-in of its own: each caller (the staff BFF, or a system caller such as
  Salesforce or Okta at the event door) holds its own key and sends it as ``X-Service-Token``; the
  key says who is calling, so one taken from a caller opens only that caller's routes (403
  ``service_not_allowed``). The BFF has already signed the person in and sends the tenants they
  may see in ``X-Tenant-Scope`` (``app.deps``). No route is for a signed-in user, so none uses
  ``@requires``.

A route that declares nothing is refused (403) and the service does not start
(``authz_core.assert_routes_declared``). With no token configured nothing can prove a caller, so
every trusted call is refused.
"""

from __future__ import annotations

import hmac
from dataclasses import replace

from authz_core import Caller, Interceptor
from fastapi import Request
from mckesson_logging import AccessDenied, get_logger

from app.callers import EVENT_SOURCE
from app.errors import ApiError
from app.event_source_oidc import EventSourceOidc, is_event_source_token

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
    """Who is calling: the holder of the service token. The comparison is constant-time."""

    async def resolve(self, request: Request, *, trusted_only: bool) -> Caller:
        route = getattr(request.scope.get("route"), "path_format", None) or "unmatched"
        if not trusted_only:
            # No route of this service is for a user (nothing declares @requires): never an allow.
            log.error(
                "access_denied",
                category="security",
                outcome="failure",
                reason="user_route_not_supported",
                route=route,
            )
            raise AccessDenied(logged=True)
        oidc: EventSourceOidc | None = getattr(request.app.state, "event_source_oidc", None)
        authorization = request.headers.get("authorization", "")
        if oidc is not None and authorization[:7].lower() == "bearer ":
            if await is_event_source_token(oidc, authorization[7:].strip()):
                return replace(TRUSTED_CALLER, service_name=EVENT_SOURCE)
            log.info(
                "auth_refused",
                category="security",
                outcome="denied",
                reason="access_token_rejected",
                route=route,
            )
            raise ApiError(401, "unauthorized", "A valid service token is required")
        expected: dict[str, str] = request.app.state.service_tokens
        if not expected:
            log.error(
                "auth_refused",
                category="security",
                outcome="failure",
                reason="service_token_unconfigured",
                route=route,
            )
            raise ApiError(401, "unauthorized", "A valid service token is required")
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
            raise ApiError(401, "unauthorized", "A valid service token is required")
        return replace(TRUSTED_CALLER, service_name=caller)


class NoUserPermissions:
    """The worker has no user routes, so there is no permission to read (never reached)."""

    async def codes_for(self, caller: Caller) -> frozenset[str] | None:
        return None


def build_interceptor() -> Interceptor:
    return Interceptor(ServiceTokenResolver(), NoUserPermissions())
