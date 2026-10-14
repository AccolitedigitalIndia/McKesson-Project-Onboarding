"""GET /me — resolve the signed-in user to their customer.

The web app calls this right after Okta login to decide where to land the
user. The customer comes from the database link, never from the client.
"""

from __future__ import annotations

from app.access import is_internal, resolve_link
from app.auth import CurrentUser
from app.data.customer_repo import DatabaseNotConfigured
from fastapi import APIRouter, HTTPException
from shared_api.schemas import MeResponse

router = APIRouter()


@router.get("/me", response_model=MeResponse, response_model_by_alias=True)
async def get_me(user: CurrentUser) -> MeResponse:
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
