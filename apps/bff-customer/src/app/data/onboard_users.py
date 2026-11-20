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


def has_identity(idp_user_id: str) -> bool:
    return bool(idp_user_id) and bool(os.getenv("OIDC_ISSUER", "").strip())


async def is_already_linked(idp_user_id: str) -> bool:
    """True when this identity-provider account is already recorded on a user (cheap pre-check)."""
    issuer = os.getenv("OIDC_ISSUER", "").strip()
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
    issuer = os.getenv("OIDC_ISSUER", "").strip()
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
