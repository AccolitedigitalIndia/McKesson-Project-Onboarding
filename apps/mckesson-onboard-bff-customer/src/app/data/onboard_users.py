"""First sign-in: an `invited` person in `onboard.user` becomes `active`.

The invitation-service writes the person to `onboard.user` as `invited` when it sends the Okta
email. The first time they sign in (the web app calls GET /me right after Okta login) this flips
the row to `active` and stamps `last_login_at`, plus the Okta details on `user_addon_info` (their
Okta id is `user_addon_info.okta_user_id`; the invitation-service normally stored it already).

The match is on the email, which comes from the verified token (or the IdP's /userinfo). A token
the server has already verified means Okta authenticated that person, so they did create their
account. A row that is not `invited` (already `active`, or `disabled`) is never touched.

This is best effort: the sign-in must never fail because of it, so any database error is logged
and swallowed. The statements are plain SQL against the shared `onboard` schema (defined in
`packages/python/mckesson-onboard-db`) so this service does not need that package.
"""

from __future__ import annotations

import asyncio
import os
import time
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from typing import Literal, NamedTuple

from app.data.customer_repo import CustomerLink
from app.db.engine import get_sessionmaker, is_db_enabled
from app.logging import get_logger
from sqlalchemy import text

logger = get_logger(__name__)

# Has this Okta account already been activated (a user that is no longer `invited`)?
_ALREADY_LINKED = text(
    """
    SELECT 1 FROM onboard.user_addon_info a
      JOIN onboard."user" u ON u.uid = a.user_uid
     WHERE a.okta_user_id = :idp_user_id AND u.status <> 'invited'
    """
)

_ACTIVATE = text(
    """
    UPDATE onboard."user"
       SET status = 'active', last_login_at = now()
     WHERE user_type = 'external' AND status = 'invited' AND lower(email) = lower(:email)
    RETURNING uid
    """
)

# `okta_user_id` is only filled in when still empty (the invitation-service normally set it), and
# only when a real identity provider signed the person in (NULL otherwise: no Okta id to record).
_ADDON = text(
    """
    UPDATE onboard.user_addon_info
       SET okta_status = 'ACTIVE', okta_activated_at = now(), last_synced_at = now(),
           sync_state = 'synced', okta_user_id = COALESCE(okta_user_id, :okta_user_id)
     WHERE user_uid = :uid
    """
)


# Sign-up completed (the activation attempt ended with Okta's interaction code, so the password or
# passkey and the email code are done): flip the invited user. Matched on the Okta id the
# invitation-service stored on user_addon_info, which the verified ID token proves. last_login_at is
# left alone: the session backend stamps it when it issues the session.
_ACTIVATE_ON_SIGNUP_BY_OKTA_ID = text(
    """
    UPDATE onboard."user" u
       SET status = 'active'
      FROM onboard.user_addon_info a
     WHERE a.user_uid = u.uid AND a.okta_user_id = :okta_user_id
       AND u.user_type = 'external' AND u.status = 'invited'
    RETURNING u.uid
    """
)

# Only when no Okta id was recorded for the person (an invitation made before the id was stored):
# the email comes from the verified ID token. A row that has a different Okta id is never matched.
_ACTIVATE_ON_SIGNUP_BY_EMAIL = text(
    """
    UPDATE onboard."user" u
       SET status = 'active'
     WHERE u.user_type = 'external' AND u.status = 'invited' AND lower(u.email) = lower(:email)
       AND NOT EXISTS (
           SELECT 1 FROM onboard.user_addon_info a
            WHERE a.user_uid = u.uid AND a.okta_user_id IS NOT NULL
       )
    RETURNING u.uid
    """
)


# Every database session of the person whose Okta user id is stored on user_addon_info.
_END_SESSIONS_BY_OKTA_ID = text(
    """
    DELETE FROM onboard.user_session s
     USING onboard.user_addon_info a
     WHERE s.user_uid = a.user_uid AND a.okta_user_id = :okta_user_id
    """
)


_END_SESSIONS_BY_USER_UID = text("DELETE FROM onboard.user_session WHERE user_uid = :user_uid")


def idp_issuer() -> str:
    """The IdP issuer: OIDC_ISSUER (Bearer path), else OKTA_ISSUER (cookie-session login)."""
    return (os.getenv("OIDC_ISSUER") or os.getenv("OKTA_ISSUER") or "").strip()


def has_identity(idp_user_id: str) -> bool:
    return bool(idp_user_id) and bool(idp_issuer())


async def is_already_linked(idp_user_id: str) -> bool:
    """True when this Okta account already belongs to an activated user (cheap pre-check)."""
    if not is_db_enabled() or not (idp_issuer() and idp_user_id):
        return False
    try:
        async with get_sessionmaker()() as session:
            result = await session.execute(_ALREADY_LINKED, {"idp_user_id": idp_user_id})
            return result.first() is not None
    except Exception as e:  # best effort; see module docstring
        logger.warning("onboard_user_link_check_failed", error=type(e).__name__)
        return False


async def activate_invited_user(*, email: str, idp_user_id: str) -> bool:
    """Flip the invited user with this email to `active`. True if a row was activated."""
    if not is_db_enabled() or not email:
        return False
    # No OIDC issuer: still activate, but do not record the id (it is not an Okta id).
    okta_user_id = idp_user_id if has_identity(idp_user_id) else None
    try:
        async with get_sessionmaker()() as session, session.begin():
            result = await session.execute(_ACTIVATE, {"email": email})
            row = result.first()
            if row is None:
                return False
            uid = row[0]
            await session.execute(_ADDON, {"uid": uid, "okta_user_id": okta_user_id})
    except Exception as e:  # best effort; see module docstring
        logger.warning("onboard_user_activation_failed", error=type(e).__name__)
        return False
    logger.info("onboard_user_activated", user_uid=str(uid))
    return True


async def activate_on_signup(*, okta_user_id: str, email: str) -> bool:
    """Sign-up completed: flip the invited user to `active` and record the Okta details.

    Called only from the activation branch of `/auth/signin/okta/complete`, after the ID token is
    verified, so `okta_user_id` and `email` are Okta's own claims. Matches the Okta id the
    invitation-service stored; the email only when no id was recorded. True if a row was flipped.
    Anyone not `invited` (already active, disabled) or unknown is left untouched, so a repeat is
    harmless (False). With no database it does nothing (False).

    Not best effort: a database error propagates, so the caller shows the failed screen with a
    reference instead of a session the backend would refuse.
    """
    if not is_db_enabled() or not okta_user_id:
        return False
    started = time.perf_counter()
    async with get_sessionmaker()() as session, session.begin():
        row = (
            await session.execute(_ACTIVATE_ON_SIGNUP_BY_OKTA_ID, {"okta_user_id": okta_user_id})
        ).first()
        matched_by = "okta_user_id"
        if row is None and email:
            row = (await session.execute(_ACTIVATE_ON_SIGNUP_BY_EMAIL, {"email": email})).first()
            matched_by = "email"
        if row is None:
            logger.info(
                "onboard_user_activation_skipped",
                reason="no_invited_user",
                duration_ms=round((time.perf_counter() - started) * 1000),
            )
            return False
        uid = row[0]
        await session.execute(_ADDON, {"uid": uid, "okta_user_id": okta_user_id})
    logger.info(
        "onboard_user_activated",
        user_uid=str(uid),
        source="signup_completed",
        matched_by=matched_by,
        duration_ms=round((time.perf_counter() - started) * 1000),
    )
    return True


# ── Can this email sign in? Only an active external user can. ──────────────────────────────────

# One query answers both "what kind is this address" and "has it an active customer account".
_KINDS_BY_EMAIL = text(
    """
    SELECT user_type, bool_or(status = 'active') FROM onboard."user"
     WHERE user_type IN ('internal', 'external') AND lower(email) = lower(:email)
     GROUP BY user_type
    """
)

# The most a sign-in request waits for the lookup: a database that hangs must not hold every
# anonymous sign-in start for the connection pool's 30 s.
KIND_LOOKUP_TIMEOUT_SECONDS = 2.0

# The most lookups in flight at once in this process. Sign-in start is anonymous, so a slow database
# plus many callers (each under its own rate limit) could otherwise take every pooled connection
# (the engine allows 10: 5 plus 5 overflow) and queue the authenticated traffic behind them. Over
# the cap a lookup does not wait: it answers "could not tell" at once, which every caller already
# handles (completion refuses, start falls back to the staff-domain list), so an overload fails
# closed. Anonymous callers stop at LOOKUP_MAX_CONCURRENT; sign-in completion (someone who has just
# authenticated) may also use LOOKUP_RESERVED_FOR_COMPLETION more, so a flood of starts cannot
# crowd it out. Together they stay under the pool, leaving connections for everything else.
LOOKUP_MAX_CONCURRENT = 6
LOOKUP_RESERVED_FOR_COMPLETION = 2
_LOOKUP_SLOTS = asyncio.Semaphore(LOOKUP_MAX_CONCURRENT)
_RESERVED_SLOTS = asyncio.Semaphore(LOOKUP_RESERVED_FOR_COMPLETION)
_authenticated: ContextVar[bool] = ContextVar("onboard_user_lookup_authenticated", default=False)


@contextmanager
def authenticated_lookup() -> Iterator[None]:
    """Lookups made inside this block are for someone who has already authenticated (sign-in
    completion): when the shared slots are full they may use the reserved ones."""
    token = _authenticated.set(True)
    try:
        yield
    finally:
        _authenticated.reset(token)


class _Found(NamedTuple):
    kinds: frozenset[str]
    active_external: bool


# A request that asks twice about the same address (staff or customer, then "has an account")
# calls `share_lookup()` first and pays for one query. Without that call nothing is remembered.
_shared: ContextVar[dict[str, _Found] | None] = ContextVar("onboard_user_lookup", default=None)


def share_lookup() -> None:
    """Remember this request's lookups, so asking again about the same address is free."""
    _shared.set({})


async def _lookup(email: str) -> _Found | None:
    """The rows for this address, or None when the database could not answer in time (an error,
    no answer within ``KIND_LOOKUP_TIMEOUT_SECONDS``, or every lookup slot busy)."""
    shared = _shared.get()
    if shared is not None and email in shared:
        return shared[email]
    slots = _LOOKUP_SLOTS
    if slots.locked():
        if _authenticated.get() and not _RESERVED_SLOTS.locked():
            slots = _RESERVED_SLOTS
        else:
            logger.warning(
                "onboard_user_lookup_shed",
                max_concurrent=LOOKUP_MAX_CONCURRENT,
                authenticated=_authenticated.get(),
            )
            return None
    started = time.perf_counter()
    try:
        async with slots:
            async with asyncio.timeout(KIND_LOOKUP_TIMEOUT_SECONDS):
                async with get_sessionmaker()() as session:
                    rows = (await session.execute(_KINDS_BY_EMAIL, {"email": email})).all()
    except Exception as e:  # the caller decides what "cannot tell" means
        logger.warning(
            "onboard_user_lookup_failed",
            error=type(e).__name__,
            duration_ms=round((time.perf_counter() - started) * 1000),
        )
        return None
    found = _Found(
        frozenset(row[0] for row in rows),
        any(row[0] == "external" and bool(row[1]) for row in rows),
    )
    if shared is not None:
        shared[email] = found
    return found


async def has_active_account(email: str) -> bool | None:
    """True if an active external user has this email, False if none does.

    None when it cannot tell (no database, or a database error): the caller lets the sign-in go on,
    and the session backend still refuses anyone who is not active.
    """
    if not is_db_enabled() or not email:
        return None
    started = time.perf_counter()
    found = await _lookup(email)
    if found is None:
        return None
    logger.info(
        "onboard_user_looked_up",
        outcome="active" if found.active_external else "not_found",
        duration_ms=round((time.perf_counter() - started) * 1000),
    )
    return found.active_external


async def user_kind(email: str) -> Literal["internal", "external", "unknown"] | None:
    """What `onboard.user` says this address is: `internal` (staff) or `external` (a customer
    contact, in any status, activated or not). A person is never both; if a data error gives both,
    staff wins and a warning is logged (never the address).

    None when no row matches or there is no database to ask. ``"unknown"`` when the database was
    asked and could not answer (an error, no answer within ``KIND_LOOKUP_TIMEOUT_SECONDS``, or too
    many lookups already running): the caller decides; most fall back to the staff-domain list,
    sign-in completion refuses.
    """
    if not is_db_enabled() or not email:
        return None
    started = time.perf_counter()
    found = await _lookup(email)
    if found is None:
        return "unknown"
    if len(found.kinds) > 1:
        logger.warning("onboard_user_kind_ambiguous")
    kind: Literal["internal", "external"] | None = (
        "internal"
        if "internal" in found.kinds
        else "external"
        if "external" in found.kinds
        else None
    )
    logger.info(
        "onboard_user_looked_up",
        outcome={"internal": "staff", "external": "customer", None: "not_found"}[kind],
        duration_ms=round((time.perf_counter() - started) * 1000),
    )
    return kind


async def may_offer_passkey_replacement(email: str) -> bool:
    """Is this address an active external user, so a lost-passkey replacement may be offered?

    Stricter than `has_active_account`: when the database cannot answer (an error), the answer
    is no, because the offer deletes every passkey on the account. With no database configured
    at all there is nothing to check against (a production start-up refuses to run that way), so
    the answer is yes and the session backend stays the last gate.
    """
    if not is_db_enabled():
        return True
    return await has_active_account(email) is True


# ── Which customer is this person? Answered from `onboard.user` and its tenant. ─────────────────
#
# An active external user belongs to one or more tenants (`onboard.user_tenant`). A customer's
# tenant has a `tenant_code` that is the customer code without its `cust-` prefix, upper-cased with
# `_` for `-` (tenant PATEL_OPHTHALMOLOGY is customer `cust-patel-ophthalmology`;
# apps/mckesson-onboard-bff-customer/scripts/seed_customer_tenants.py creates them). The join on
# `customers` means a
# tenant that is not a customer (the UNASSIGNED placeholder invitees start in) is not a link. When a
# person belongs to several customers the oldest membership wins. The name is the tenant's own.

_CUSTOMER_FOR_USER = """
    SELECT c.customer_code, t.name
      FROM onboard."user" u
      JOIN onboard.user_tenant ut ON ut.user_uid = u.uid
      JOIN onboard.tenant t ON t.uid = ut.tenant_uid
      JOIN customers c ON c.customer_code = 'cust-' || lower(replace(t.tenant_code, '_', '-'))
     WHERE u.user_type = 'external' AND u.status = 'active' AND t.status = 'active'
       AND {match}
     ORDER BY ut.created_at, t.tenant_code
     LIMIT 1
"""
_CUSTOMER_BY_IDP = text(
    _CUSTOMER_FOR_USER.format(
        match="EXISTS (SELECT 1 FROM onboard.user_addon_info a "
        "WHERE a.user_uid = u.uid AND a.okta_user_id = :idp_user_id)"
    )
)
_CUSTOMER_BY_EMAIL = text(_CUSTOMER_FOR_USER.format(match="lower(u.email) = lower(:email)"))

# Everyone is a member for now: `onboard` has no owner/member concept yet (its group and permission
# tables are empty).
DEFAULT_ROLE = "member"


async def find_customer_link(*, idp_user_id: str = "", email: str = "") -> CustomerLink | None:
    """The customer this active external user belongs to, by Okta id, else by email.

    Best effort, like the rest of this module: with no database, or on a database error, it answers
    None and the caller falls back to the older lookup.
    """
    if not is_db_enabled():
        return None
    issuer = idp_issuer()
    if idp_user_id and issuer:
        statement, params, how = _CUSTOMER_BY_IDP, {"idp_user_id": idp_user_id}, "idp"
    elif email:
        statement, params, how = _CUSTOMER_BY_EMAIL, {"email": email}, "email"
    else:
        return None
    try:
        async with get_sessionmaker()() as session:
            row = (await session.execute(statement, params)).first()
    except Exception as e:  # best effort; see module docstring
        logger.warning("customer_link_lookup_failed", matched_by=how, error=type(e).__name__)
        return None
    if row is None:
        return None
    logger.info(
        "customer_link_resolved", source="onboard_user", matched_by=how, customer_code=row[0]
    )
    return CustomerLink(customer_code=row[0], customer_name=row[1], role=DEFAULT_ROLE)


async def end_sessions_for_okta_user(okta_user_id: str) -> int:
    """End every database session of the person with this Okta user id (a password reset).

    Unlike the best-effort helpers above this raises on a database error: the caller must know
    whether the sessions are really gone. Returns 0 without a database or without an id.
    """
    if not is_db_enabled() or not okta_user_id:
        return 0
    async with get_sessionmaker()() as session, session.begin():
        result = await session.execute(_END_SESSIONS_BY_OKTA_ID, {"okta_user_id": okta_user_id})
        return int(result.rowcount or 0)  # type: ignore[attr-defined]


async def end_sessions_for_user(user_uid: str) -> int:
    """End every database session of this OnBoard user (Okta took their access away).

    Raises on a database error, like `end_sessions_for_okta_user`: the Okta event is then
    redelivered. Returns 0 without a database.
    """
    if not is_db_enabled() or not user_uid:
        return 0
    async with get_sessionmaker()() as session, session.begin():
        result = await session.execute(_END_SESSIONS_BY_USER_UID, {"user_uid": user_uid})
        return int(result.rowcount or 0)  # type: ignore[attr-defined]
