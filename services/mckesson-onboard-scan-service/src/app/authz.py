"""Who may call this service: the shared interceptor, with an API-key resolver.

`POST /scan` is `@trusted_service` (the customer API, holding `INTERNAL_API_KEY`, acting for no
user); `/health` and `/livez` are `@public`. There are no user routes and no database.

Fail closed, in every environment: a call without the right key is refused (401), and the service
does not start without one (`app.config`). The key is read only from the `X-API-Key` header and
never logged. This is the identity layer on top of the NetworkPolicy: a pod that is allowed to
reach the port still cannot scan without the key.
"""

from __future__ import annotations

import hmac
from typing import NoReturn

from authz_core import Caller, Interceptor
from fastapi import HTTPException, Request
from mckesson_logging import Category, Outcome, get_logger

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
    """A `CallerResolver`: `X-API-Key` against `INTERNAL_API_KEY`, compared in constant time."""

    async def resolve(self, request: Request, *, trusted_only: bool) -> Caller:
        route = getattr(request.scope.get("route"), "path_format", None) or "unmatched"
        settings: Settings = request.app.state.settings
        if not trusted_only:
            self._refuse("not_a_user_route", route, request.method)

        key = settings.internal_api_key
        configured = key.get_secret_value() if key is not None else ""
        if not configured:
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
        log.info(
            "access_denied",
            category=Category.SECURITY,
            outcome=Outcome.DENIED,
            reason=reason,
            route=route,
            method=method,
        )
        raise HTTPException(status_code=401, detail=_DETAIL)


class NoPermissions:
    """No user has any permission here, so a `@requires` route added by mistake is refused."""

    async def codes_for(self, caller: Caller) -> frozenset[str] | None:
        return None


def build_interceptor() -> Interceptor:
    return Interceptor(ApiKeyResolver(), NoPermissions())
