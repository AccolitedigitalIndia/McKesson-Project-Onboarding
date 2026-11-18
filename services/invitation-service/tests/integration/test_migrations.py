"""The migration creates the table with the `staged` default and rejects bad statuses."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

import pytest
from alembic.config import Config
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncConnection


def test_default_status_is_staged_and_check_rejects_unknown(
    migrated_database: Config, db_runner: Callable[..., Any]
) -> None:
    async def insert(conn: AsyncConnection) -> str:
        result = await conn.execute(
            text("INSERT INTO invitations (email) VALUES ('x@y.com') RETURNING status")
        )
        return str(result.scalar_one())

    assert db_runner(insert) == "staged"

    async def bad(conn: AsyncConnection) -> None:
        await conn.execute(
            text("INSERT INTO invitations (email, status) VALUES ('z@y.com', 'nope')")
        )

    with pytest.raises(IntegrityError):
        db_runner(bad)
