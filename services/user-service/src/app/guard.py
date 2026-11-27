"""The route guard of this service: deny by default, on every route.

Every route declares who may call it (``session_core.guard``):

* ``@public``: health and readiness only.
* ``@trusted_service``: an internal caller that holds the shared secret (``X-Service-Token``) and
  acts for no user: ``invitation-service`` and the ``bff-internal`` admin pass-through. The secret
  is the check (``require_service_token``); ``bff-internal`` authorizes the staff member
  (``roles.manage``) before it calls, and ``X-Actor-Uid`` is believed only because of this check.
* ``@requires("...")``: a call made for a signed-in user, with the short-lived signed token a BFF
  mints per call. The permission is read from the database on that call.

A route that declares nothing is refused (403) and the service does not start (``assert_guarded``).
"""

from __future__ import annotations

import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from session_core.guard import DbLookup, Lookup, ServiceGuard
from session_core.policy import SessionPolicy
from session_core.tokens import ServiceTokenVerifier

from app.config import Settings
from app.deps import require_service_token
from app.errors import ApiError

logger = logging.getLogger("user_service")

# Who may call this service, and who the token is for. The BFF mints tokens with the same values.
SERVICE_TOKEN_ISSUER = "bff-customer"
SERVICE_TOKEN_AUDIENCE = "user-service"


def _shared_secret_check(request: Request) -> None:
    """Refuses (401) unless the caller sent the shared secret; the same check every route had."""
    try:
        require_service_token(request, request.headers.get("x-service-token"))
    except ApiError:
        route = getattr(request.scope.get("route"), "path_format", None) or "unmatched"
        # The route and method only: never the credential that was sent.
        logger.warning(
            "access_denied reason=service_token_rejected route=%s method=%s", route, request.method
        )
        raise


def build_guard(app: FastAPI, settings: Settings) -> ServiceGuard:
    # No public keys configured: the verifier holds none, so every user token is refused (fail
    # closed). Routes for trusted services do not use it.
    verifier = ServiceTokenVerifier(
        settings.service_token_public_keys or {}, SERVICE_TOKEN_ISSUER, SERVICE_TOKEN_AUDIENCE
    )

    @asynccontextmanager
    async def lookup() -> AsyncIterator[Lookup]:
        # The session factory exists only once the app has started, so it is read per call.
        async with app.state.session_factory() as db:
            yield DbLookup(db)

    return ServiceGuard(
        verifier,
        lookup,
        SessionPolicy.from_env(),
        trusted_service_check=_shared_secret_check,
    )
