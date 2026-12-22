"""Who is making this call, read from what the authorization interceptor already verified."""

from __future__ import annotations

import uuid

from fastapi import Request

from audit_core.types import Actor

ACTOR_HEADER = "x-actor-uid"


def _uuid_or_none(raw: str | None) -> uuid.UUID | None:
    try:
        return uuid.UUID(raw) if raw else None
    except ValueError:
        return None


def resolve_actor(request: Request) -> Actor | None:
    """The person and/or service behind the request, or ``None`` when neither is known.

    The interceptor puts the verified ``Caller`` on ``request.state.caller``. A signed-in user is
    the person. A trusted service names the person it acts for in ``X-Actor-Uid`` (believed only
    because the service key was checked), and is itself recorded as the service.
    """
    caller = getattr(request.state, "caller", None)
    person: uuid.UUID | None = getattr(caller, "user_uid", None)
    service: str | None = None
    if caller is not None and getattr(caller, "trusted_service", False):
        service = getattr(caller, "service_name", None) or "trusted_service"
        person = person or _uuid_or_none(request.headers.get(ACTOR_HEADER))
    if person is None and service is None:
        return None
    return Actor(
        user_uid=person,
        service=service,
        idp_user_id=getattr(caller, "idp_user_id", None),
        session_uid=getattr(caller, "session_uid", None),
    )
