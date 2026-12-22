"""One interceptor per app: deny by default, before every route.

Register it once, before any route is added (a router copies the app's dependencies when a route
is added): ``FastAPI(dependencies=[Depends(Interceptor(resolver, permissions))])``. Then call
``authz_core.audit.assert_routes_declared(app)`` at start-up.

The decision, in this order:

1. a route with no declaration: 403, ``access_denied`` with reason ``route_undeclared`` (a
   forgotten decorator denies); a declaration of an unknown kind is refused the same way;
2. ``@public``: allowed, nothing is read;
3. the resolver turns the credentials into a ``Caller`` (its 401 / 503 propagate), so an anonymous
   caller learns nothing about the permission store;
4. ``@trusted_service``: only a trusted-service caller (403 ``not_trusted_service`` otherwise),
   no permission lookup. A route that names its callers (``@trusted_service_for``) admits only
   those services, by the name their credential carries (403 ``service_not_allowed`` otherwise,
   also for a trusted caller with no name);
5. every other route is for a user: a trusted-service caller is refused (403 ``not_a_user``) on
   ``@authenticated``, ``@requires`` and ``@requires_any`` alike;
6. ``@authenticated``: allowed;
7. the user's permission codes are read on this call, under a timeout. Any failure is 503, never an
   allow; no user row is 403; a missing code is 403.

Every 403 writes exactly one ``access_denied`` line with a ``reason``. A 503 (the store failed)
writes one ``permission_lookup_failed`` error line; a 401 is the resolver's (``auth_refused``).

The verified caller (with the codes read) is on ``request.state.caller``; handlers use
``get_caller``. Logging follows ADR-0005: ids, a reason and the route template; never a token, a
cookie, an email, a name or a body.
"""

from __future__ import annotations

import asyncio
import dataclasses
import time
from typing import NoReturn

from fastapi import HTTPException, Request
from mckesson_logging import AccessDenied, get_logger

from authz_core.declarations import declaration_of
from authz_core.sources import CallerResolver, PermissionSource
from authz_core.types import Caller

log = get_logger(__name__)

CALLER_STATE = "caller"
DEFAULT_LOOKUP_TIMEOUT_SECONDS = 3.0


def _forbidden() -> HTTPException:
    # Every refusal is logged where it happens, with its reason: the access-denied handler adds
    # the envelope and the reference, not a second log line.
    denied: HTTPException = AccessDenied(logged=True)  # mypy skips mckesson_logging
    return denied


def _unavailable() -> HTTPException:
    return HTTPException(status_code=503, detail="Service unavailable")


def _ms(started: float) -> float:
    return round((time.monotonic() - started) * 1000, 2)


def _user_id(caller: Caller) -> str | None:
    return str(caller.user_uid) if caller.user_uid is not None else None


class Interceptor:
    """The app-level authorization dependency. See the module docstring for the decision order."""

    def __init__(
        self,
        resolver: CallerResolver,
        permissions: PermissionSource,
        *,
        lookup_timeout: float = DEFAULT_LOOKUP_TIMEOUT_SECONDS,
    ) -> None:
        if lookup_timeout <= 0:
            raise ValueError("lookup_timeout must be above zero")
        self._resolver = resolver
        self._permissions = permissions
        self._lookup_timeout = lookup_timeout

    async def __call__(self, request: Request) -> None:
        route = request.scope.get("route")
        path = getattr(route, "path_format", None) or "unmatched"
        method = request.method
        declaration = declaration_of(getattr(route, "endpoint", None))

        if declaration is None:
            log.error(
                "access_denied",
                category="security",
                outcome="failure",
                reason="route_undeclared",
                method=method,
                route=path,
            )
            raise _forbidden()
        if declaration.kind == "public":
            return

        trusted_route = declaration.kind == "trusted_service"
        caller = await self._resolver.resolve(request, trusted_only=trusted_route)

        if trusted_route:
            if not caller.trusted_service:
                self._deny("not_trusted_service", caller, path, method)
            if declaration.callers and caller.service_name not in declaration.callers:
                self._deny("service_not_allowed", caller, path, method)
            setattr(request.state, CALLER_STATE, caller)
            return

        # Every other route is for a signed-in user: a trusted service is no user.
        if caller.trusted_service:
            self._deny("not_a_user", caller, path, method)

        if declaration.kind == "authenticated":
            setattr(request.state, CALLER_STATE, caller)
            return

        started = time.monotonic()
        try:
            async with asyncio.timeout(self._lookup_timeout):
                granted = await self._permissions.codes_for(caller)
        except Exception as exc:  # fail closed on anything, a timeout included
            # Type only: the message can carry SQL parameters.
            log.error(
                "permission_lookup_failed",
                reason="store_unavailable",
                error=type(exc).__name__,
                duration_ms=_ms(started),
                user_id=_user_id(caller),
                route=path,
                method=method,
            )
            raise _unavailable() from exc

        if granted is None:
            self._deny("no_user_row", caller, path, method)

        needed = declaration.codes
        if declaration.kind == "all" and needed:
            allowed = all(code in granted for code in needed)
        elif declaration.kind == "any" and needed:
            allowed = any(code in granted for code in needed)
        else:  # an unknown kind or a forged declaration with no codes: never an allow
            log.error(
                "access_denied",
                category="security",
                outcome="failure",
                reason="invalid_declaration",
                kind=str(declaration.kind),
                user_id=_user_id(caller),
                route=path,
                method=method,
            )
            raise _forbidden()
        if not allowed:
            # A signed-in user was refused: the line carries their id and, from the request
            # context, the caller's address (`client_ip`).
            # TODO(CM): also send this refusal to CM once that process is defined; the log stays.
            log.info(
                "access_denied",
                category="security",
                outcome="denied",
                reason="missing_permission",
                needs=declaration.kind,
                required=sorted(needed),
                user_id=_user_id(caller),
                route=path,
                method=method,
            )
            raise _forbidden()

        setattr(request.state, CALLER_STATE, dataclasses.replace(caller, permissions=granted))

    @staticmethod
    def _deny(reason: str, caller: Caller, path: str, method: str) -> NoReturn:
        # TODO(CM): also send this refusal to CM once that process is defined; the log stays.
        log.info(
            "access_denied",
            category="security",
            outcome="denied",
            reason=reason,
            user_id=_user_id(caller),
            idp_user_id=caller.idp_user_id,
            service=caller.service_name,
            route=path,
            method=method,
        )
        raise _forbidden()


def get_caller(request: Request) -> Caller:
    """The verified caller (a ``@public`` route has none: 401). Usable as a dependency."""
    caller = getattr(request.state, CALLER_STATE, None)
    if not isinstance(caller, Caller):
        raise HTTPException(status_code=401, detail="Unauthorized")
    return caller
