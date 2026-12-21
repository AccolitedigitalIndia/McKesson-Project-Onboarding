"""Who may call this service: the shared interceptor, with an API-key resolver.

Every invitation route is ``@trusted_service`` (a BFF holding ``INTERNAL_API_KEY``, acting for no
user); ``/health`` and ``/livez`` are ``@public``. There are no user routes and no database.

Fail closed: with no key configured every protected call is refused (401, reason
``api_key_unconfigured``), in every environment except an explicit ``ENVIRONMENT=local``
(``Settings.api_key_open``). The key is read only from the ``X-API-Key`` header (not the query
string, not ``Authorization``) and never logged.
"""

from __future__ import annotations

import hmac
from typing import NoReturn

from authz_core import Caller, Interceptor
from fastapi import HTTPException, Request
from mckesson_logging import get_logger

from app.config import Settings

log = get_logger(__name__)

API_KEY_HEADER = "x-api-key"
_DETAIL = "Invalid or missing API key"


def _trusted() -> Caller:
    return Caller(
        user_uid=None,
        user_type=None,
        tenant_uids=frozenset(),
        session_uid=None,
        idp_user_id=None,
        trusted_service=True,
    )


class ApiKeyResolver:
    """A ``CallerResolver``: ``X-API-Key`` against ``INTERNAL_API_KEY``, in constant time.

    The settings are read from ``request.app.state`` at each call (set at start-up).
    """

    async def resolve(self, request: Request, *, trusted_only: bool) -> Caller:
        route = getattr(request.scope.get("route"), "path_format", None) or "unmatched"
        settings: Settings = request.app.state.settings
        if not trusted_only:
            # A user route: this service has none, and an API key is no user.
            self._refuse("not_a_user_route", route, request.method)

        key = settings.internal_api_key
        configured = key.get_secret_value() if key is not None else ""
        if not configured:
            if settings.api_key_open:
                return _trusted()
            log.error("api_key_unconfigured", route=route, method=request.method)
            self._refuse("api_key_unconfigured", route, request.method)

        sent = request.headers.get(API_KEY_HEADER)
        if sent is None:
            self._refuse("missing_api_key", route, request.method)
        if not hmac.compare_digest(sent.encode(), configured.encode()):
            self._refuse("invalid_api_key", route, request.method)
        return _trusted()

    @staticmethod
    def _refuse(reason: str, route: str, method: str) -> NoReturn:
        # The reason, route and method only: never the key that was sent or the one configured.
        # A missing key in the configuration is a misconfiguration, not a caller refused: it is an
        # error with outcome failure, so a count of access_denied lines means callers refused
        # (ADR-0007).
        if reason == "api_key_unconfigured":
            log_line, outcome = log.error, "failure"
        else:
            log_line, outcome = log.info, "denied"
        log_line(
            "access_denied",
            category="security",
            outcome=outcome,
            reason=reason,
            route=route,
            method=method,
        )
        raise HTTPException(status_code=401, detail=_DETAIL)


class NoPermissions:
    """The permission source of a service with no user routes and no database: no user has any
    permission, so a ``@requires`` route added by mistake is refused (403), never allowed."""

    async def codes_for(self, caller: Caller) -> frozenset[str] | None:
        return None


def build_interceptor() -> Interceptor:
    return Interceptor(ApiKeyResolver(), NoPermissions())
