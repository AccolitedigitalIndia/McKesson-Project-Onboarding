"""Who is acting: the person the staff BFF names, and whether they may configure.

The BFF has signed the person in and sends their uid in ``X-Actor-Uid``; this service believes it
only because the call carries the ``bff-internal`` key (a per-call signed token is not used yet).
The permission is asked of the user-service on every call: a role an admin removes stops working at
once.
"""

from __future__ import annotations

import asyncio
import time
import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Annotated

from fastapi import Depends, Header, Request
from mckesson_logging import AccessDenied, get_logger
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import get_session
from app.errors import ApiError
from app.identity import current as current_identity

log = get_logger(__name__)

ACTOR_HEADER = "X-Actor-Uid"
LOOKUP_TIMEOUT_SECONDS = 3.0

PermissionLoader = Callable[[AsyncSession, uuid.UUID], Awaitable[frozenset[str]]]


async def staff_permissions(session: AsyncSession, user_uid: uuid.UUID) -> frozenset[str]:
    """What the person may do now, asked of the user-service on this call (never from a token and
    never kept). A user-service that cannot answer raises, and the route answers 503, never an
    allow. ``session`` is not used: the roles are the user-service's."""
    return await current_identity().permission_codes(user_uid)


@dataclass(frozen=True)
class Actor:
    """Who the staff BFF says is acting. ``uid`` is None only for a call with no person, allowed
    only where ``CONFIGURATOR_ALLOW_DEV_ACTOR`` is on (``ENVIRONMENT=local`` only), and never
    approves or publishes (``needs_person``)."""

    uid: uuid.UUID | None

    @property
    def dev(self) -> bool:
        return self.uid is None

    @property
    def name(self) -> str | None:
        return str(self.uid) if self.uid is not None else None


def needs_person(actor: Actor | None) -> Actor:
    """The person behind an approval or a publish: the system (dev) actor is refused always, so the
    two-person rule cannot be bypassed by leaving ``X-Actor-Uid`` out."""
    if actor is None or actor.uid is None:
        log.warning("access_denied", reason="person_required")
        raise ApiError(403, "person_required", "This needs a signed-in person, not the system user")
    return actor


def needs_any(*codes: str) -> Callable[..., Awaitable[Actor | None]]:
    """A route dependency: the call must be made for a person who holds one of ``codes``.

    No actor is a 400 (or the system user where dev actors are allowed), no permission a 403, a
    store failure a 503 (never an allow).
    """
    if not codes:
        raise ValueError("needs_any needs at least one permission code")

    async def check(
        request: Request,
        session: Annotated[AsyncSession, Depends(get_session)],
        x_actor_uid: Annotated[str | None, Header()] = None,
    ) -> Actor | None:
        route = getattr(request.scope.get("route"), "path_format", None) or "unmatched"
        if x_actor_uid is None:
            if request.app.state.allow_dev_actor:  # no sign-in, no permissions (local only)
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
        return Actor(uid)

    return check
