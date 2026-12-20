"""The configurator's clone copies the columns it lists: the list equals the database."""

from __future__ import annotations

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection

from app.repository.configurator import _CLONE_COLUMNS


@pytest.mark.parametrize("table", sorted(_CLONE_COLUMNS))
async def test_the_clone_columns_equal_the_database(db: AsyncConnection, table: str) -> None:
    rows = await db.execute(
        text(
            "SELECT column_name FROM information_schema.columns "
            "WHERE table_schema = 'config' AND table_name = :t ORDER BY ordinal_position"
        ),
        {"t": table},
    )
    assert list(_CLONE_COLUMNS[table]) == [r[0] for r in rows]
