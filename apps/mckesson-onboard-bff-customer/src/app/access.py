"""Customer-scoped authorization.

An external user may only touch the customer their Okta identity is linked to
(`customer_users`, keyed on the immutable `sub`). Staff are scoped by tenant
(ADR-0008): a customer record here carries no owning internal tenant, so only
staff who see every tenant (the McKesson super tenant) may access one.

Enforcement is active only when a database is configured (that is where the
links live). With no DATABASE_URL the in-memory fixture mode keeps its old, unscoped
behavior so local development and the test-suite work. The local mock sign-in
(`app.mock.users`) keeps enforcement on, with its users' customers held in memory.
"""

from __future__ import annotations

import os

import httpx
from app.auth import AuthContext
from app.data import customer_repo, onboard_users
from app.data.customer_repo import CustomerLink
from app.db.engine import get_sessionmaker, is_db_enabled
from app.logging import get_logger
from app.mock import users as mock_users
from auth_core.oidc import internal_groups, is_internal  # noqa: F401 (re-exported)
from authz_core import get_caller
from fastapi import HTTPException, Request
from mckesson_db.access import load_staff_tenants, tenant_scope
from mckesson_logging import AccessDenied
from sqlalchemy.exc import SQLAlchemyError

logger = get_logger(__name__)


def enforcement_enabled() -> bool:
    return is_db_enabled() or mock_users.enabled()


async def _email_from_userinfo(user: AuthContext) -> str | None:
    """Ask the IdP for the user's email when the access token has no email claim.

    Okta access tokens omit `email` unless a custom claim is configured, but the
    `email` scope entitles the same token to call `<issuer>/v1/userinfo`. Only
    used for the one-time invite claim, so it costs a call at first login only.
    """
    # OIDC_ISSUER is the Bearer path's issuer; OKTA_ISSUER is the cookie-session login's.
    issuer = (os.getenv("OIDC_ISSUER") or os.getenv("OKTA_ISSUER") or "").rstrip("/")
    if not issuer or not user.access_token:
        return None
    try:
        async with httpx.AsyncClient(timeout=5.0) as client:
            resp = await client.get(
                f"{issuer}/v1/userinfo",
                headers={"Authorization": f"Bearer {user.access_token}"},
            )
        resp.raise_for_status()
        info = resp.json()
    except (httpx.HTTPError, ValueError) as e:
        logger.warning("userinfo_failed", error=str(e))
        return None
    # The IdP is explicit when it has not verified the address; never claim on that.
    if info.get("email_verified") is False:
        return None
    email = info.get("email")
    return email if isinstance(email, str) and email else None


async def resolve_link(user: AuthContext) -> CustomerLink | None:
    """The caller's customer: from their `onboard.user` and its tenant, else the older link table.

    The person is looked up in `onboard.user` by identity-provider id, then (once, for a first
    login before the id is recorded) by email. The email, from the token else the IdP's /userinfo,
    is trusted only for that lookup and the one-time claim of an older `customer_users` invite
    (Okta emails are admin-managed); every later request is resolved by id.

    A local mock user (`app.mock.users`) is answered from memory, with no database lookup.
    """
    mock = mock_users.by_email(user.email)
    if mock is not None:
        link = mock_users.customer_link(mock)
        logger.info(
            "customer_link_resolved",
            source="mock_users",
            customer_code=link.customer_code if link else None,
        )
        return link
    link = await onboard_users.find_customer_link(idp_user_id=user.link_key)
    if link is not None:
        return link
    link = await customer_repo.get_link_for_sub(user.link_key)
    if link is None:
        email = user.email or await _email_from_userinfo(user)
        if email:
            link = await onboard_users.find_customer_link(email=email)
            if link is None:
                link = await customer_repo.claim_invite(user.link_key, email)
        if link is None:
            # Flags only, never the identity or email: which lookup had nothing to go on.
            logger.info(
                "customer_link_not_found",
                has_idp_id=bool(user.idp_user_id),
                has_email=bool(email),
                issuer_configured=bool(onboard_users.idp_issuer()),
            )
    return link


async def may_access_customer(customer_id: str | None, user: AuthContext, request: Request) -> bool:
    """The one customer-isolation rule: may `user` see `customer_id`? The unscoped fixture mode
    and super-tenant staff may see every customer; other staff none; anyone else only their own.

    The caller's own customer is read FIRST, even when `customer_id` is None (an identifier nobody
    holds): an unknown id and another customer's id then cost the same database work, so timing
    reveals nothing about who holds what. A None id is never allowed (and is not logged).
    """
    if not enforcement_enabled():
        return True
    if is_internal(user):
        if await _sees_every_tenant(request):
            return True
        if customer_id is not None:
            logger.info(
                "access_denied",
                category="security",
                outcome="denied",
                reason="not_super_tenant_staff",
                customer_id=customer_id,
            )
        return False
    link = await resolve_link(user)
    if customer_id is None:
        return False
    if link is None or link.customer_code != customer_id:
        # Ids only (the caller's idp_user_id is already on the log line): the customer asked for.
        logger.info(
            "access_denied",
            category="security",
            outcome="denied",
            reason="other_customer" if link is not None else "no_customer_link",
            customer_id=customer_id,
        )
        return False
    return True


async def require_customer_access(customer_id: str, user: AuthContext, request: Request) -> None:
    """404 unless `user` may access `customer_id` (404, not 403: don't confirm existence)."""
    if not await may_access_customer(customer_id, user, request):
        raise HTTPException(status_code=404, detail="Customer not found")


def require_internal(user: AuthContext) -> None:
    """403 unless the caller is McKesson staff."""
    if enforcement_enabled() and not is_internal(user):
        raise AccessDenied(reason="not_staff")


async def require_super_tenant_staff(request: Request, user: AuthContext) -> None:
    """403 unless the caller is staff AND a member of the super tenant (ADR-0008).

    The staff paths of this BFF read cases of the older in-memory engine, which carry no owning
    internal tenant, so a tenant filter cannot be applied: only the staff who see every tenant
    anyway may use them. A store error is a 503, never an allow. The local mock sign-in keeps
    its users (dev only; they have no tenant rows). Not enforced without a database."""
    require_internal(user)
    if not await _sees_every_tenant(request):
        raise AccessDenied(reason="not_super_tenant_staff")


async def _sees_every_tenant(request: Request) -> bool:
    """Is this staff caller's tenant scope every tenant? A store error is a 503, never an allow.
    True without a database (no tenants to read) and for a local mock user."""
    if not is_db_enabled():  # tenants live in the database: nothing to check without one
        return True
    caller = get_caller(request)
    if mock_users.by_uid(caller.user_uid) is not None:
        return True
    try:
        async with get_sessionmaker()() as session:
            tenants = await load_staff_tenants(session, caller.user_uid)
    except SQLAlchemyError as exc:
        # Fail closed: a store error is never an allow (ADR-0007).
        logger.error("super_tenant_check_failed", error_type=type(exc).__name__, exc_info=True)
        raise HTTPException(status_code=503, detail="Access check unavailable") from exc
    return tenant_scope(t.uid for t in tenants).everything
