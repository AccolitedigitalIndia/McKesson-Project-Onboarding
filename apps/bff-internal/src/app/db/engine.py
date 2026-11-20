"""The service's database engine and session factory, from `DATABASE_URL`.

Built with the shared `mckesson_db` helpers so this service gets the same protections as every
other one (connection checks and recycling, server-side statement and idle-transaction timeouts,
no bound parameters in logs). Accepts the usual URL forms (`postgresql://...`,
`postgresql+asyncpg://...`, `?sslmode=require`); see `mckesson_db.normalize_url`.

The engine is created on first use, so importing this module never connects.
"""

from __future__ import annotations

import os

from mckesson_db import create_db_engine, create_session_factory
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

APPLICATION_NAME = "bff-internal"

_engine: AsyncEngine | None = None
_sessionmaker: async_sessionmaker[AsyncSession] | None = None


def database_url() -> str | None:
    return os.getenv("DATABASE_URL", "").strip() or None


def is_db_enabled() -> bool:
    return database_url() is not None


def get_sessionmaker() -> async_sessionmaker[AsyncSession]:
    global _engine, _sessionmaker
    if _sessionmaker is None:
        url = database_url()
        if url is None:
            raise RuntimeError("DATABASE_URL is not set")
        _engine = create_db_engine(url, application_name=APPLICATION_NAME)
        _sessionmaker = create_session_factory(_engine)
    return _sessionmaker


async def dispose_engine() -> None:
    global _engine, _sessionmaker
    if _engine is not None:
        await _engine.dispose()
    _engine = None
    _sessionmaker = None
