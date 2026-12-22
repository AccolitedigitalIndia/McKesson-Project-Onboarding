"""The authorization interceptor of a service with no routes beyond the health probes.

Every route declares itself (``@public`` for the probes); anything else is refused. This service
has no user and no trusted caller to resolve, so the resolver refuses every request that is not a
public route, and nobody holds any permission.
"""

from __future__ import annotations

from typing import NoReturn

from authz_core import Caller, Interceptor
from fastapi import HTTPException, Request
from mckesson_logging import get_logger

log = get_logger(__name__)


class NoCallers:
    async def resolve(self, request: Request, *, trusted_only: bool) -> Caller:
        route = getattr(request.scope.get("route"), "path_format", None) or "unmatched"
        self._refuse("no_callers", route, request.method)

    @staticmethod
    def _refuse(reason: str, route: str, method: str) -> NoReturn:
        log.info(
            "access_denied",
            category="security",
            outcome="denied",
            reason=reason,
            route=route,
            method=method,
        )
        raise HTTPException(status_code=401, detail="Not available")


class NoPermissions:
    async def codes_for(self, caller: Caller) -> frozenset[str] | None:
        return None


def build_interceptor() -> Interceptor:
    return Interceptor(NoCallers(), NoPermissions())
