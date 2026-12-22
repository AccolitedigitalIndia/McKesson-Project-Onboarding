"""The route guard of this service: deny by default, on every route (the shared interceptor).

Every route declares who may call it (``authz_core``):

* ``@public``: health and readiness only.
* ``@trusted_service_for("...")``: an internal service acting for no user. Each calling service
  has its own key (``CASE_SERVICE_TOKENS``, sent as ``X-Service-Token``); the key says which
  service is calling (``require_service_token``) and the route admits only the services it names
  (``app.callers``), so a key taken from one service opens only that service's routes (403
  ``service_not_allowed`` on any other). Two callers today: the workflow runner (the case routes and
  the read of the current onboarding settings) and the staff API, ``bff-internal`` (the onboarding
  settings
  admin routes; it has checked ``configurator.access``, and the route reads that person's permission
  from the database again, from ``X-Actor-Uid``).
* ``@requires("...")``: a call made for a signed-in user, with the short-lived signed token a BFF
  mints per call. ``session_core``'s ``ServiceTokenResolver`` verifies the token and the session;
  the permission is read from the database on that call by the interceptor.

A route that declares nothing is refused (403) and the service does not start
(``authz_core.assert_routes_declared``).

Tenant scoping (ADR-0008, decision): the runner is trusted for it. The onboarding settings routes
(``bff-internal``, and the runner's read) are global configuration: they hold no tenant data and
never touch a case, so there is nothing to scope. Every case route takes a bare
``case_uid`` or opportunity id and does not check that the caller may act for the case's tenant:
the runner is the one caller of those, it holds the case it is processing, and the service has no
user identity to scope by. A second caller, or any route that serves a user, must add a tenant check
first. The service does still refuse what would corrupt data (a case in another tenant, a primary
user who is not an external primary member of the case's tenant).
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from authz_core import Caller, DbPermissionSource, Interceptor
from fastapi import FastAPI, Request
from session_core.policy import SessionPolicy
from session_core.resolvers import DbSessionLookup, ServiceTokenResolver, SessionLookup
from session_core.tokens import ServiceTokenVerifier

from app.config import Settings
from app.deps import require_service_token
from app.errors import ApiError

# Who may call this service, and who the token is for. The BFF mints tokens with the same values.
SERVICE_TOKEN_ISSUER = "bff-customer"
SERVICE_TOKEN_AUDIENCE = "case-service"


class _ServiceTokenRefused(ApiError):
    """The service-key refusal: the same 401 and body as ``ApiError``, plus the ``reason`` the
    resolver writes as the ONE ``access_denied`` line of this refusal."""

    def __init__(self, error: ApiError, reason: str) -> None:
        super().__init__(error.status_code, error.code, error.message)
        self.reason = reason


def _service_key_check(request: Request) -> str:
    """Refuses (401) unless the caller sent a calling service's key; returns that service's name,
    which the interceptor matches against the callers the route names.

    It writes no log line of its own: the resolver logs the refusal once, with this reason (never
    the credential that was sent).
    """
    try:
        return require_service_token(request, request.headers.get("x-service-token"))
    except ApiError as exc:
        reason = (
            "service_token_rejected"
            if request.app.state.service_tokens
            else "service_token_unconfigured"
        )
        raise _ServiceTokenRefused(exc, reason) from None


class _AppPermissions:
    """``DbPermissionSource`` on the app's session factory, read at each call: the factory exists
    only once the app has started."""

    def __init__(self, app: FastAPI) -> None:
        self._app = app

    async def codes_for(self, caller: Caller) -> frozenset[str] | None:
        return await DbPermissionSource(self._app.state.session_factory).codes_for(caller)


def build_interceptor(app: FastAPI, settings: Settings) -> Interceptor:
    # No public keys configured: the verifier holds none, so every user token is refused (fail
    # closed). Routes for trusted services do not use it.
    verifier = ServiceTokenVerifier(
        settings.service_token_public_keys or {}, SERVICE_TOKEN_ISSUER, SERVICE_TOKEN_AUDIENCE
    )

    @asynccontextmanager
    async def lookup() -> AsyncIterator[SessionLookup]:
        # The session factory exists only once the app has started, so it is read per call.
        async with app.state.session_factory() as db:  # reads only
            yield DbSessionLookup(db)

    resolver = ServiceTokenResolver(
        verifier, lookup, SessionPolicy.from_env(), trusted_check=_service_key_check
    )
    return Interceptor(resolver, _AppPermissions(app))
