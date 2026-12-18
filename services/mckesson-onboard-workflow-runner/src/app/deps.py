"""Which tenants' data a call may reach (who may call at all is ``app.guard``).

The worker is internal: only a BFF holding the service token can reach it. The BFF has already
signed the person in and works out, from the database and on every request, which tenants they
belong to (ADR-0008); it sends them in ``X-Tenant-Scope``. The worker trusts that header the way it
trusts the token, and applies the one rule, ``mckesson_db.access.tenant_scope``: a member of the
super tenant sees every case, anyone else the cases their tenants own, and no tenants (or no header)
means nothing.
"""

from __future__ import annotations

import asyncio
import time
import uuid
from collections.abc import AsyncIterator, Awaitable, Callable
from dataclasses import dataclass
from typing import Annotated

from authz_core import get_caller
from fastapi import Depends, Header, Request
from mckesson_db.access import TenantScope, load_permission_codes, tenant_scope
from mckesson_db.constants import UserType
from mckesson_logging import AccessDenied, get_logger
from sqlalchemy.ext.asyncio import AsyncSession

from app.callers import EVENT_SOURCE
from app.db import get_session
from app.errors import ApiError

log = get_logger(__name__)

SCOPE_HEADER = "X-Tenant-Scope"


def parse_scope(raw: str) -> TenantScope:
    """``"<uuid>,<uuid>"`` to a scope. An empty value is an empty scope (nothing). 400 when a part
    is not a uuid: the message never echoes it."""
    try:
        tenants = [uuid.UUID(part.strip()) for part in raw.split(",") if part.strip()]
    except ValueError:
        raise ApiError(400, "bad_tenant_scope", f"{SCOPE_HEADER} must list tenant ids") from None
    return tenant_scope(tenants)


async def required_scope(
    x_tenant_scope: Annotated[str | None, Header()] = None,
) -> TenantScope:
    """The scope of a call made for a person. Without the header it is EMPTY: a caller that forgets
    it gets nothing, never everything."""
    return parse_scope(x_tenant_scope) if x_tenant_scope is not None else tenant_scope([])


async def intake_slot(request: Request) -> AsyncIterator[None]:
    """One of the few places in the event door's queue. Taken before the request touches the
    database, so a request that waits holds no connection; at most ``intake_slots`` events work at
    once (each may hold a connection through calls to the services), and the rest are turned away
    after ``intake_wait_seconds`` with a 503 the sender retries. A route that declares this must
    list it before ``get_session``."""
    slots: asyncio.Semaphore = request.app.state.intake_slots
    try:
        await asyncio.wait_for(slots.acquire(), request.app.state.intake_wait_seconds)
    except TimeoutError:
        log.warning("event_turned_away", reason="runner_busy")
        raise ApiError(503, "runner_busy", "The runner is busy; try again shortly") from None
    try:
        yield
    finally:
        slots.release()


async def event_scope(
    request: Request, x_tenant_scope: Annotated[str | None, Header()] = None
) -> TenantScope | None:
    """For the event door. ``None`` is a system event (Salesforce, Okta, an adapter), and only the
    ``event-source`` key may send one: its events have no person behind them. Anyone else is a
    BFF acting for a person and must send their scope: a call without it is refused (400), never
    treated as trusted."""
    if get_caller(request).service_name == EVENT_SOURCE:
        return None
    if x_tenant_scope is None:
        raise ApiError(400, "tenant_scope_required", f"{SCOPE_HEADER} is required")
    return parse_scope(x_tenant_scope)


# ------------------------------------------------------------------------- who is acting
ACTOR_HEADER = "X-Actor-Uid"
LOOKUP_TIMEOUT_SECONDS = 3.0

PermissionLoader = Callable[[AsyncSession, uuid.UUID], Awaitable[frozenset[str]]]


async def staff_permissions(session: AsyncSession, user_uid: uuid.UUID) -> frozenset[str]:
    """What the person may do now, read from the database on this call (never from a token)."""
    return await load_permission_codes(session, user_uid, UserType.INTERNAL)


@dataclass(frozen=True)
class Actor:
    """Who the staff BFF says is acting. ``uid`` is None only for the local Runner, which has no
    sign-in (``dev``): the service refuses to run the Runner outside ``ENVIRONMENT=local``."""

    uid: uuid.UUID | None
    # what the person may do, as read from the database on this call (empty for the local Runner)
    permissions: frozenset[str] = frozenset()

    @property
    def dev(self) -> bool:
        return self.uid is None

    @property
    def name(self) -> str | None:
        return str(self.uid) if self.uid is not None else None


def needs_any(*codes: str) -> Callable[..., Awaitable[Actor | None]]:
    """A route dependency: the call must be made for a person who holds one of ``codes``.

    The staff BFF has signed the person in and sends their uid in ``X-Actor-Uid``; the worker
    believes it only because the call carries the ``bff-internal`` key (a per-call signed token is
    not used yet). The permission is read from the database on every call: a role an administrator
    removes stops working at once. No actor is a 400, no permission a 403, a store failure a 503
    (never an allow). The ``event-source`` key has no person behind it and gets ``None`` (its
    routes admit no one else, so this never opens a staff route to it).
    """
    if not codes:
        raise ValueError("needs_any needs at least one permission code")

    async def check(
        request: Request,
        session: Annotated[AsyncSession, Depends(get_session)],
        x_actor_uid: Annotated[str | None, Header()] = None,
    ) -> Actor | None:
        route = getattr(request.scope.get("route"), "path_format", None) or "unmatched"
        if get_caller(request).service_name == EVENT_SOURCE:
            return None
        if x_actor_uid is None:
            if request.app.state.test_ui_enabled:  # local Runner: no sign-in, no permissions
                log.warning("dev_actor_used", route=route)
                return Actor(None)
            raise ApiError(400, "actor_required", f"{ACTOR_HEADER} is required")
        try:
            uid = uuid.UUID(x_actor_uid)
        except ValueError:
            raise ApiError(400, "actor_invalid", f"{ACTOR_HEADER} must be a user id") from None
        loader: PermissionLoader = request.app.state.permission_loader
        started = time.monotonic()
        try:
            async with asyncio.timeout(LOOKUP_TIMEOUT_SECONDS):
                granted = await loader(session, uid)
        except Exception as exc:  # fail closed on anything, a timeout included
            log.error(
                "permission_lookup_failed",
                reason="store_unavailable",
                error=type(exc).__name__,
                duration_ms=round((time.monotonic() - started) * 1000, 2),
                user_id=str(uid),
                route=route,
            )
            raise ApiError(503, "permission_lookup_failed", "Service unavailable") from exc
        if not granted.intersection(codes):
            log.warning(
                "access_denied",
                reason="missing_permission",
                needs="any",
                required=sorted(codes),
                user_id=str(uid),
                route=route,
            )
            raise AccessDenied(logged=True)
        return Actor(uid, frozenset(granted))

    return check
