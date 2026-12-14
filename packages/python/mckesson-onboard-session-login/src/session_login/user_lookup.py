"""Match a verified Okta sign-in to a row in `onboard.user`.

`session-core` never matches an identity to a user or activates an account, so the BFF does it
here, inside the sign-in's transaction. Where a person's Okta identity lives (migrations 0006-0008):

* an **external** user's Okta id is `user_addon_info.okta_user_id` (the invitation-service stores
  it when it invites them);
* an **internal** user (staff) has no Okta id on the user at all: staff are matched by their email,
  which is unique among internal users, and get their roles from the portal (`user_group`).

So the lookup is:

1. by `user_addon_info.okta_user_id`, the normal case for an external user;
2. otherwise by the verified email, among **active** external users whose Okta id is not recorded
   yet (their id is then recorded) and internal users. It matches only when exactly one row fits:
   email is not unique across the two types, and a sign-in must never guess who it is.

A sign-in never activates anyone: an `invited` user is found by id, and `session-core` refuses them
(`NotActive`) until sign-up completion (`/auth/signin/okta/complete`) activates them. The email is a
lookup key only and is never logged. Plain SQL on the shared `onboard` schema, like
the BFFs' own `onboard_users` data modules, so this does not import the ORM models.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass

from mckesson_logging import get_logger
from session_core.sessions import UserRef
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

log = get_logger(__name__)

_BY_OKTA_ID = text(
    """
    SELECT u.uid, u.user_type, u.status
      FROM onboard."user" u
      JOIN onboard.user_addon_info a ON a.user_uid = u.uid
     WHERE a.okta_user_id = :okta_user_id
    """
)
# Candidates for a first sign-in: an active external user with no Okta id recorded yet, or a staff
# member. FOR UPDATE so two overlapping first sign-ins take turns.
_BY_EMAIL = text(
    """
    SELECT u.uid, u.user_type, u.status
      FROM onboard."user" u
      LEFT JOIN onboard.user_addon_info a ON a.user_uid = u.uid
     WHERE lower(u.email) = lower(:email)
       AND (
             u.user_type = 'internal'
          OR (u.user_type = 'external' AND u.status = 'active' AND a.okta_user_id IS NULL)
           )
       FOR UPDATE OF u
    """
)
_RECORD_OKTA_ID = text(
    """
    UPDATE onboard.user_addon_info
       SET okta_user_id = :okta_user_id
     WHERE user_uid = :uid AND okta_user_id IS NULL
    """
)
_TOUCH_LOGIN = text('UPDATE onboard."user" SET last_login_at = now() WHERE uid = :uid')
_IDENTITY = text(
    """
    SELECT a.okta_user_id, u.email, u.display_name
      FROM onboard."user" u
      LEFT JOIN onboard.user_addon_info a ON a.user_uid = u.uid
     WHERE u.uid = :uid
    """
)


async def is_linked(db: AsyncSession, okta_user_id: str) -> bool:
    """Whether this Okta id is already recorded on a user, so the sign-in needs no email."""
    return (await db.execute(_BY_OKTA_ID, {"okta_user_id": okta_user_id})).first() is not None


async def find_login_user(
    db: AsyncSession,
    *,
    okta_user_id: str,
    email: str | None,
    only_user_type: str | None = None,
) -> UserRef | None:
    """The user this sign-in is for, or None when no single row fits.

    `only_user_type` limits the match to one kind of user (the staff BFF passes `internal`): a row
    of the other type is not a candidate, so a customer signing in there matches nothing and
    nothing is recorded on their row. Never creates a row."""
    row = (await db.execute(_BY_OKTA_ID, {"okta_user_id": okta_user_id})).first()
    if row is not None:
        if only_user_type is not None and row.user_type != only_user_type:
            log.info("login_user_not_found", matched_by="okta_id", reason="wrong_user_type")
            return None
        return UserRef(uid=row.uid, user_type=row.user_type, status=row.status)

    if not email:
        log.info("login_user_not_found", matched_by="okta_id", has_email=False)
        return None
    candidates = [
        c
        for c in (await db.execute(_BY_EMAIL, {"email": email})).all()
        if only_user_type is None or c.user_type == only_user_type
    ]
    if len(candidates) != 1:
        # None, or several people share the address: never guess which one this sign-in is.
        log.info("login_user_not_found", matched_by="email", candidates=len(candidates))
        return None

    found = candidates[0]
    if found.user_type == "external":
        # Record who they are at Okta (the unique index refuses an id another user already holds).
        recorded = await db.execute(
            _RECORD_OKTA_ID, {"uid": found.uid, "okta_user_id": okta_user_id}
        )
        if getattr(recorded, "rowcount", 0) != 1:
            # Another sign-in got there first, or this person has no add-on row: never hand a
            # session to an identity that could not be recorded against the user.
            log.info("login_user_not_found", matched_by="email", reason="link_not_recorded")
            return None
    log.info("login_user_linked", user_id=str(found.uid), user_type=found.user_type)
    return UserRef(uid=found.uid, user_type=found.user_type, status=found.status)


async def record_login(db: AsyncSession, user_uid: uuid.UUID) -> None:
    """Stamp the last sign-in. Called only once a session was issued, so a refused sign-in (an
    invited or disabled user, no role) leaves no trace in `last_login_at`."""
    await db.execute(_TOUCH_LOGIN, {"uid": user_uid})


@dataclass(frozen=True)
class UserIdentity:
    """Read from the user row on each request; never stored in the session, never logged.

    `idp_user_id` is empty for staff, who have no Okta id on their user.
    """

    idp_user_id: str
    email: str
    name: str


async def identity_for(db: AsyncSession, user_uid: uuid.UUID) -> UserIdentity | None:
    """Who this user is: the Okta id (external users), the email and the name."""
    row = (await db.execute(_IDENTITY, {"uid": user_uid})).first()
    if row is None:
        return None
    return UserIdentity(
        idp_user_id=str(row.okta_user_id or ""),
        email=str(row.email or ""),
        name=str(row.display_name or ""),
    )
