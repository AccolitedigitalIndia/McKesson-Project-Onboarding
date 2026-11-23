"""First sign-in: an `invited` person in `onboard.user` becomes `active`.

The invitation-service writes the person to `onboard.user` as `invited` when it sends the Okta
email. The first time they sign in (the web app calls GET /me right after Okta login) this flips
the row to `active`, records who they are at the identity provider (`idp_issuer` + `idp_user_id`)
and stamps `last_login_at`, plus the Okta details on `user_addon_info`.

The match is on the email, which comes from the verified token (or the IdP's /userinfo). A token
the server has already verified means Okta authenticated that person, so they did create their
account. A row that is not `invited` (already `active`, or `disabled`) is never touched.

This is best effort: the sign-in must never fail because of it, so any database error is logged
and swallowed. The statements are plain SQL against the shared `onboard` schema (defined in
`packages/python/db-migrations`) so this service does not need that package.
"""

from __future__ import annotations

import os

from app.data.customer_repo import CustomerLink
from app.db.engine import get_sessionmaker, is_db_enabled
from app.logging import get_logger
from sqlalchemy import text

logger = get_logger(__name__)

_ALREADY_LINKED = text(
    'SELECT 1 FROM onboard."user" WHERE idp_issuer = :issuer AND idp_user_id = :idp_user_id'
)

_ACTIVATE = text(
    """
    UPDATE onboard."user"
       SET status = 'active', idp_issuer = :issuer, idp_user_id = :idp_user_id,
           last_login_at = now()
     WHERE user_type = 'external' AND status = 'invited' AND lower(email) = lower(:email)
    RETURNING uid
    """
)

_ACTIVATE_NO_IDP = text(
    """
    UPDATE onboard."user"
       SET status = 'active', last_login_at = now()
     WHERE user_type = 'external' AND status = 'invited' AND lower(email) = lower(:email)
    RETURNING uid
    """
)

_ADDON = text(
    """
    UPDATE onboard.user_addon_info
       SET okta_status = 'ACTIVE', okta_activated_at = now(), last_synced_at = now(),
           sync_state = 'synced'
     WHERE user_uid = :uid
    """
)


# The invitation is complete in Okta (the person set their password): flip the invited user that
# holds this Okta id (stored by the invitation-service on user_addon_info). The IdP pair is filled
# in as on first sign-in, but only where it is still empty; last_login_at is left alone because
# nobody has signed in to the portal yet.
_ACTIVATE_BY_OKTA_ID = text(
    """
    UPDATE onboard."user" u
       SET status = 'active',
           idp_issuer = COALESCE(u.idp_issuer, :issuer),
           idp_user_id = COALESCE(u.idp_user_id, :okta_user_id)
      FROM onboard.user_addon_info a
     WHERE a.user_uid = u.uid AND a.okta_user_id = :okta_user_id
       AND u.user_type = 'external' AND u.status = 'invited'
    RETURNING u.uid
    """
)

# Same, when no issuer is configured (the table needs issuer and id set together, or neither).
_ACTIVATE_BY_OKTA_ID_NO_IDP = text(
    """
    UPDATE onboard."user" u
       SET status = 'active'
      FROM onboard.user_addon_info a
     WHERE a.user_uid = u.uid AND a.okta_user_id = :okta_user_id
       AND u.user_type = 'external' AND u.status = 'invited'
    RETURNING u.uid
    """
)


def idp_issuer() -> str:
    """The IdP issuer: OIDC_ISSUER (Bearer path), else OKTA_ISSUER (cookie-session login)."""
    return (os.getenv("OIDC_ISSUER") or os.getenv("OKTA_ISSUER") or "").strip()


def has_identity(idp_user_id: str) -> bool:
    return bool(idp_user_id) and bool(idp_issuer())


async def is_already_linked(idp_user_id: str) -> bool:
    """True when this identity-provider account is already recorded on a user (cheap pre-check)."""
    issuer = idp_issuer()
    if not is_db_enabled() or not (issuer and idp_user_id):
        return False
    try:
        async with get_sessionmaker()() as session:
            result = await session.execute(
                _ALREADY_LINKED, {"issuer": issuer, "idp_user_id": idp_user_id}
            )
            return result.first() is not None
    except Exception as e:  # best effort; see module docstring
        logger.warning("onboard_user_link_check_failed", error=type(e).__name__)
        return False


async def activate_invited_user(*, email: str, idp_user_id: str) -> bool:
    """Flip the invited user with this email to `active`. True if a row was activated."""
    if not is_db_enabled() or not email:
        return False
    issuer = idp_issuer()
    try:
        async with get_sessionmaker()() as session, session.begin():
            if has_identity(idp_user_id):
                result = await session.execute(
                    _ACTIVATE, {"email": email, "issuer": issuer, "idp_user_id": idp_user_id}
                )
            else:
                # Mock auth / no OIDC issuer: still activate, but leave the IdP pair empty (the
                # table requires issuer and id to be set together or not at all).
                result = await session.execute(_ACTIVATE_NO_IDP, {"email": email})
            row = result.first()
            if row is None:
                return False
            uid = row[0]
            await session.execute(_ADDON, {"uid": uid})
    except Exception as e:  # best effort; see module docstring
        logger.warning("onboard_user_activation_failed", error=type(e).__name__)
        return False
    logger.info("onboard_user_activated", user_uid=str(uid))
    return True


async def activate_by_okta_user_id(okta_user_id: str) -> bool:
    """Flip the invited user whose Okta id is `okta_user_id` to `active`. True if one was flipped.

    Unlike the sign-in path this is not best effort: a database error propagates so the caller
    answers 5xx and Okta redelivers the event. Anyone not `invited` (already active, disabled) or
    with no matching Okta id is left untouched, so a repeated or unrelated event is harmless.
    """
    if not is_db_enabled() or not okta_user_id:
        return False
    issuer = idp_issuer()
    async with get_sessionmaker()() as session, session.begin():
        if issuer:
            result = await session.execute(
                _ACTIVATE_BY_OKTA_ID, {"okta_user_id": okta_user_id, "issuer": issuer}
            )
        else:
            result = await session.execute(
                _ACTIVATE_BY_OKTA_ID_NO_IDP, {"okta_user_id": okta_user_id}
            )
        row = result.first()
        if row is None:
            return False
        uid = row[0]
        await session.execute(_ADDON, {"uid": uid})
    logger.info("onboard_user_activated", user_uid=str(uid), source="okta_event")
    return True


# ── Which customer is this person? Answered from `onboard.user` and its tenant. ─────────────────
#
# An active external user belongs to a tenant. A customer's tenant has a `tenant_code` that is the
# customer code without its `cust-` prefix, upper-cased with `_` for `-` (tenant PATEL_OPHTHALMOLOGY
# is customer `cust-patel-ophthalmology`; apps/bff-customer/scripts/seed_customer_tenants.py creates
# them). The join on `customers` means a tenant that is not a customer (the UNASSIGNED placeholder
# invitees start in) is not a link. The name shown is the tenant's own.

_CUSTOMER_FOR_USER = """
    SELECT c.customer_code, t.name
      FROM onboard."user" u
      JOIN onboard.tenant t ON t.uid = u.tenant_uid
      JOIN customers c ON c.customer_code = 'cust-' || lower(replace(t.tenant_code, '_', '-'))
     WHERE u.user_type = 'external' AND u.status = 'active' AND t.status = 'active'
       AND {match}
     LIMIT 1
"""
_CUSTOMER_BY_IDP = text(
    _CUSTOMER_FOR_USER.format(match="u.idp_issuer = :issuer AND u.idp_user_id = :idp_user_id")
)
_CUSTOMER_BY_EMAIL = text(_CUSTOMER_FOR_USER.format(match="lower(u.email) = lower(:email)"))

# Everyone is a member for now: `onboard` has no owner/member concept yet (its group and permission
# tables are empty).
DEFAULT_ROLE = "member"


async def find_customer_link(*, idp_user_id: str = "", email: str = "") -> CustomerLink | None:
    """The customer this active external user belongs to, by identity-provider id, else by email.

    Best effort, like the rest of this module: with no database, or on a database error, it answers
    None and the caller falls back to the older lookup.
    """
    if not is_db_enabled():
        return None
    issuer = idp_issuer()
    if idp_user_id and issuer:
        statement, params, how = (
            _CUSTOMER_BY_IDP,
            {"issuer": issuer, "idp_user_id": idp_user_id},
            "idp",
        )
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
