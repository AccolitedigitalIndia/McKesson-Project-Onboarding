from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Query, Response
from mckesson_db.constants import UserStatus, UserType
from sqlalchemy.exc import IntegrityError

from app.deps import get_actor_uid, get_repository
from app.errors import ApiError, map_integrity_error
from app.repository import UserRepository
from app.schemas import UserCreate, UserOut, UserPage

router = APIRouter(prefix="/users", tags=["users"])

Repo = Annotated[UserRepository, Depends(get_repository)]
Actor = Annotated[uuid.UUID | None, Depends(get_actor_uid)]


def not_found() -> ApiError:
    return ApiError(404, "not_found", "User not found")


@router.post("", status_code=201, response_model=UserOut)
async def create_user(body: UserCreate, repo: Repo, actor: Actor, response: Response) -> object:
    try:
        user = await repo.create(body, actor)
    except IntegrityError as exc:
        raise map_integrity_error(exc) from exc
    response.headers["Location"] = f"/users/{user.uid}"
    return user


@router.get("/{uid}", response_model=UserOut)
async def get_user(uid: uuid.UUID, repo: Repo) -> object:
    user = await repo.get(uid)
    if user is None:
        raise not_found()
    return user


@router.get("", response_model=UserPage)
async def list_users(
    repo: Repo,
    tenant_uid: uuid.UUID | None = None,
    user_type: UserType | None = None,
    status: UserStatus | None = None,
    email: Annotated[str | None, Query(max_length=320)] = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> object:
    users, total = await repo.list(
        tenant_uid=tenant_uid,
        user_type=user_type,
        status=status,
        email=email,
        limit=limit,
        offset=offset,
    )
    return {"items": users, "total": total, "limit": limit, "offset": offset}
