"""A small per-client request limit for the open password routes (local, dev and QA only).

The routes take no session, so anyone who can reach them can call them. The per-account lockout
stops guessing at one account but not enumeration through `/status`, nor locking other people out;
this limit is by client address, in front of both. It lives in the process (a sliding window per
client and route), so each replica counts for itself: enough for a dev/QA tool, and it needs no
extra store. Behind the ingress the client is the entry the trusted proxy appended to
`X-Forwarded-For` (`TRUSTED_PROXY_COUNT`, default 1, never less than 1), the same rule the customer
API's limiter uses.
"""

from __future__ import annotations

import os
import time
from collections import deque
from collections.abc import Awaitable, Callable

from fastapi import HTTPException, Request
from mckesson_logging import get_logger

log = get_logger(__name__)

WINDOW_SECONDS = 60.0
# Requests per client per window, by route.
LIMITS = {"status": 30, "login": 10, "set-password": 10}
# Clients remembered at once; the oldest are dropped past this, so the table stays bounded.
MAX_CLIENTS = 10_000

_hits: dict[tuple[str, str], deque[float]] = {}


def _trusted_proxies() -> int:
    try:
        return max(1, int(os.getenv("TRUSTED_PROXY_COUNT", "1")))
    except ValueError:
        return 1


def client_ip(request: Request) -> str:
    forwarded = request.headers.get("x-forwarded-for")
    if forwarded:
        parts = [p.strip() for p in forwarded.split(",") if p.strip()]
        count = _trusted_proxies()
        if len(parts) >= count:
            return parts[-count]
    if request.client and request.client.host:
        return request.client.host
    return "unknown"


def allow(route: str, client: str, *, now: float | None = None) -> float | None:
    """None when the call may go ahead (and is counted), else the seconds until it may."""
    moment = time.monotonic() if now is None else now
    key = (route, client)
    window = _hits.get(key)
    if window is None:
        if len(_hits) >= MAX_CLIENTS:
            _hits.pop(next(iter(_hits)))
        window = _hits[key] = deque()
    while window and moment - window[0] >= WINDOW_SECONDS:
        window.popleft()
    if len(window) >= LIMITS[route]:
        return max(1.0, WINDOW_SECONDS - (moment - window[0]))
    window.append(moment)
    return None


def reset() -> None:
    """Forget every count (tests)."""
    _hits.clear()


def limit(route: str) -> Callable[[Request], Awaitable[None]]:
    """A FastAPI dependency: 429 with `Retry-After` once a client is over the limit for `route`."""

    async def dependency(request: Request) -> None:
        wait = allow(route, client_ip(request))
        if wait is not None:
            log.warning("password_login_rate_limited", route=route)
            raise HTTPException(
                status_code=429,
                detail="rate_limited",
                headers={"Retry-After": str(int(wait))},
            )

    return dependency
