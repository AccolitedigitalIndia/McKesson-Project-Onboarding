"""Data access for `items`. Routes never build queries themselves.

Repositories `flush()` (so constraint violations surface here and can be
translated into domain errors) but never `commit()` — the caller owns the
transaction boundary.
"""

from __future__ import annotations

import uuid
from collections.abc import Mapping, Sequence
from typing import Any

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import Item


class DuplicateItemNameError(Exception):
    def __init__(self, name: str) -> None:
        super().__init__(f"an item named {name!r} already exists")
        self.name = name


_UNIQUE_NAME_CONSTRAINT = "uq_items_name"


def _is_unique_name_violation(exc: IntegrityError) -> bool:
    # SQLAlchemy's asyncpg adapter keeps the driver exception as __cause__;
    # asyncpg exposes the violated constraint as a structured attribute.
    driver_exc = getattr(exc.orig, "__cause__", None)
    constraint = getattr(driver_exc, "constraint_name", None)
    if constraint is not None:
        return bool(constraint == _UNIQUE_NAME_CONSTRAINT)
    return _UNIQUE_NAME_CONSTRAINT in str(exc.orig)  # other drivers


class ItemRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def get(self, item_id: uuid.UUID) -> Item | None:
        return await self._session.get(Item, item_id)

    async def list_page(self, *, limit: int, offset: int) -> Sequence[Item]:
        stmt = select(Item).order_by(Item.created_at, Item.id).limit(limit).offset(offset)
        return (await self._session.scalars(stmt)).all()

    async def create(self, *, name: str, description: str | None) -> Item:
        item = Item(name=name, description=description)
        self._session.add(item)
        await self._flush(name)
        return item

    async def update(self, item: Item, changes: Mapping[str, Any]) -> Item:
        for field, value in changes.items():
            setattr(item, field, value)
        await self._flush(item.name)
        return item

    async def delete(self, item: Item) -> None:
        await self._session.delete(item)
        await self._session.flush()

    async def _flush(self, name: str) -> None:
        try:
            await self._session.flush()
        except IntegrityError as exc:
            if _is_unique_name_violation(exc):
                raise DuplicateItemNameError(name) from exc
            raise
