"""GET /me/access: who the signed-in staff member is to the portal and what they may do."""

from __future__ import annotations

from app.deps import Staff
from authz_core import authenticated
from fastapi import APIRouter
from pydantic import BaseModel

router = APIRouter(prefix="/me", tags=["me"])


class AccessResponse(BaseModel):
    user_uid: str
    groups: list[str]
    permissions: list[str]


@router.get("/access", response_model=AccessResponse)
@authenticated
async def my_access(staff: Staff) -> AccessResponse:
    """Any signed-in staff member (the screens that say what happens next need no permission).
    Empty ``groups`` and ``permissions`` mean "signed in, but no role assigned yet"."""
    return AccessResponse(
        user_uid=str(staff.user_uid),
        groups=list(staff.groups),
        permissions=list(staff.permissions),
    )
