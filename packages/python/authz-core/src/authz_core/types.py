"""The verified caller of a route, as the interceptor hands it to handlers."""

from __future__ import annotations

import uuid
from dataclasses import dataclass


@dataclass(frozen=True)
class Caller:
    """Who is calling. Holds no token or cookie: it must never end up in a log or a response.

    A signed-in user has ``user_uid`` and ``user_type`` (and ``session_uid`` when the service knows
    the session). A trusted internal service acting for no user has ``trusted_service=True`` and no
    user fields. ``permissions`` is empty from a resolver; the interceptor fills it with the codes
    it read on this call for a ``@requires`` / ``@requires_any`` route.
    """

    user_uid: uuid.UUID | None
    user_type: str | None
    tenant_uids: frozenset[uuid.UUID]
    session_uid: uuid.UUID | None
    idp_user_id: str | None
    trusted_service: bool
    permissions: frozenset[str] = frozenset()
    # Which trusted service this is (the name its credential belongs to); None for a user, and for
    # a trusted service that is not told apart from the others.
    service_name: str | None = None
