"""Sample CRUD resource — the vertical slice to copy (route → repository → model).

No authentication: services under `services/` are internal-only and reached
through a BFF on a private network (see services/README.md). Add a
service-to-service auth dependency here before exposing a service any wider.
"""

from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, HTTPException, Query, Response, status

from app.db.models import Item
from app.db.session import SessionDep
from app.repositories.items import DuplicateItemNameError, ItemRepository
from app.schemas.item import ItemCreate, ItemPage, ItemRead, ItemUpdate

router = APIRouter(prefix="/items", tags=["items"])


async def _get_or_404(repo: ItemRepository, item_id: uuid.UUID) -> Item:
    item = await repo.get(item_id)
    if item is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="item not found")
    return item


def _conflict(exc: DuplicateItemNameError) -> HTTPException:
    return HTTPException(status.HTTP_409_CONFLICT, detail=str(exc))


@router.get("", response_model=ItemPage)
async def list_items(
    session: SessionDep,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> ItemPage:
    items = await ItemRepository(session).list_page(limit=limit, offset=offset)
    return ItemPage(items=[ItemRead.model_validate(i) for i in items], limit=limit, offset=offset)


@router.post("", response_model=ItemRead, status_code=status.HTTP_201_CREATED)
async def create_item(body: ItemCreate, session: SessionDep) -> Item:
    try:
        item = await ItemRepository(session).create(name=body.name, description=body.description)
    except DuplicateItemNameError as exc:
        raise _conflict(exc) from exc
    await session.commit()
    return item


@router.get("/{item_id}", response_model=ItemRead)
async def get_item(item_id: uuid.UUID, session: SessionDep) -> Item:
    return await _get_or_404(ItemRepository(session), item_id)


@router.patch("/{item_id}", response_model=ItemRead)
async def update_item(item_id: uuid.UUID, body: ItemUpdate, session: SessionDep) -> Item:
    repo = ItemRepository(session)
    item = await _get_or_404(repo, item_id)
    try:
        await repo.update(item, body.model_dump(exclude_unset=True))
    except DuplicateItemNameError as exc:
        raise _conflict(exc) from exc
    await session.commit()
    return item


@router.delete("/{item_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_item(item_id: uuid.UUID, session: SessionDep) -> Response:
    repo = ItemRepository(session)
    await repo.delete(await _get_or_404(repo, item_id))
    await session.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)
