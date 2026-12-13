"""GET /me — the signed-in user: which customer they belong to, and first-sign-in activation.

The web app calls this right after Okta login to decide where to land the
user. The customer comes from the database link, never from the client.
"""

from __future__ import annotations

from app.access import _email_from_userinfo, is_internal, resolve_link
from app.auth import AuthContext, CurrentUser
from app.data import onboard_users
from app.data.customer_repo import DatabaseNotConfigured
from app.db.engine import is_db_enabled
from authz_core import authenticated
from fastapi import APIRouter, HTTPException
from shared_api.schemas import MeResponse

router = APIRouter()


async def _activate_invited_user(user: AuthContext) -> None:
    """First sign-in turns an `invited` onboard.user into `active` (best effort, never raises)."""
    if not is_db_enabled():
        return
    if await onboard_users.is_already_linked(user.link_key):
        return  # signed in before: nothing to flip, and no /userinfo call needed
    email = user.email or await _email_from_userinfo(user)
    if email:
        await onboard_users.activate_invited_user(email=email, idp_user_id=user.link_key)


@router.get("/me", response_model=MeResponse, response_model_by_alias=True)
@authenticated
async def get_me(user: CurrentUser) -> MeResponse:
    # TEMPORARY: first-sign-in activation is switched off so sign-up completion
    # (/auth/signin/okta/complete) is the only thing that flips invited -> active.
    # Restore before merging.
    # await _activate_invited_user(user)
    try:
        link = await resolve_link(user)
    except DatabaseNotConfigured as e:
        raise HTTPException(status_code=503, detail="Customer directory is not configured") from e
    return MeResponse(
        user_id=user.user_id,
        email=user.email or None,
        linked=link is not None,
        is_internal=is_internal(user),
        customer_id=link.customer_code if link else None,
        customer_name=link.customer_name if link else None,
        role=link.role if link else None,
    )
