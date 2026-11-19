from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Response
from sqlalchemy.exc import IntegrityError

from app.deps import get_actor_uid, get_repository
from app.errors import ApiError, map_integrity_error
from app.repository import UserRepository
from app.schemas import UserCreate, UserOut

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
