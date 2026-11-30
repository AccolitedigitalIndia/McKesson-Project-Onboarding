"""Match a caller the session does not name a user row for to its existing `onboard.user` row.

A session in the database knows its user row. A mock sign-in (the in-memory login of local
development) or a Bearer token (the customer BFF) carries only a verified email, so the BFF matches
it to its own row by that email and the user type (staff or customer). Both BFFs share this module:
the rules are the same and the same security property holds in both.

* A row is **never created** here. A caller with no matching active row is refused (403,
  `no_user_row`); several rows are refused too (`user_ambiguous`): a lookup must never guess.
* Only an **active** row of the caller's type counts (a disabled or invited account does not).
* The lookup reads only, under a timeout. A store error or a timeout is a 503, never an allow, and
  is logged by type only (the message of a database error can carry SQL parameters).
* Logs carry ids and a reason, never the email.
"""

from __future__ import annotations

import dataclasses
import time
import uuid
from collections.abc import Awaitable, Callable, Sequence
from typing import Any

from authz_core.types import Caller
from onboard_logging import AccessDenied, get_logger
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from session_login.wiring import elapsed_ms, run_lookup

log = get_logger(__name__)

DEFAULT_LOOKUP_TIMEOUT_SECONDS = 3.0

# The caller's own row: an active user of the caller's type with this email. Email is unique among
# staff but not across the two types, and a customer address may (in principle) appear twice: only
# exactly one row is a match, never a guess.
_USER_BY_EMAIL = text(
    """
    SELECT u.uid
      FROM onboard."user" u
     WHERE lower(u.email) = lower(:email)
       AND u.user_type = :user_type
       AND u.status = 'active'
     LIMIT 2
    """
)

UidLookup = Callable[[str, str], Awaitable[list[uuid.UUID]]]


async def user_uids_by_email(
    sessionmaker: async_sessionmaker[AsyncSession], email: str, user_type: str
) -> list[uuid.UUID]:
    """The active `onboard.user` rows of this type with this email (at most two are read).

    Reads only; a database error propagates and the caller answers 503."""
    async with sessionmaker() as db:
        rows = await db.execute(_USER_BY_EMAIL, {"email": email, "user_type": user_type})
        found: Sequence[Any] = rows.scalars().all()
    return [uuid.UUID(str(uid)) for uid in found]


async def caller_with_user_row(
    caller: Caller,
    *,
    email: str | None,
    lookup: UidLookup,
    route: str,
    method: str,
    timeout: float = DEFAULT_LOOKUP_TIMEOUT_SECONDS,
) -> Caller:
    """`caller` with its `onboard.user` row, matched by the verified `email` and the caller's type.

    `lookup(email, user_type)` returns the matching row ids (a BFF passes its own, bound to its
    engine). Raises 503 when the lookup fails or times out, and a logged `AccessDenied` (403) when
    no single active row fits. Every refusal writes exactly one `access_denied` line."""
    cleaned = (email or "").strip()
    uids: list[uuid.UUID] = []
    if cleaned and caller.user_type:
        user_type = caller.user_type
        started = time.monotonic()
        uids = await run_lookup(
            lambda: lookup(cleaned, user_type),
            timeout=timeout,
            error_event="user_lookup_failed",
            reason="user_lookup_failed",
            route=route,
            method=method,
        )
        log.debug(
            "user_row_lookup_completed",
            rows=len(uids),
            duration_ms=elapsed_ms(started),
            route=route,
        )
    if len(uids) != 1:
        log.warning(
            "access_denied",
            reason="no_user_row" if not uids else "user_ambiguous",
            user_type=caller.user_type,
            idp_user_id=caller.idp_user_id,
            route=route,
            method=method,
        )
        raise AccessDenied(logged=True)
    return dataclasses.replace(caller, user_uid=uids[0])
