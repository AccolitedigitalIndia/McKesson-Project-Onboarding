"""Async SQLAlchemy engine, configured from the `DATABASE_URL` env var.

`DATABASE_URL` unset means "no database": the customer repository falls back
to the in-memory fixture store (tests, quick local demos). Set it to point at
local Postgres now and Azure Database for PostgreSQL later — nothing else in
the code changes.

Accepted forms (all normalized to the asyncpg driver):
    postgresql://user:pass@host:5432/db
    postgresql+asyncpg://user:pass@host:5432/db
    postgresql://...?sslmode=require     (libpq spelling used by Azure docs)
"""

from __future__ import annotations

import os
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

_engine: AsyncEngine | None = None
_sessionmaker: async_sessionmaker[AsyncSession] | None = None


def database_url() -> str | None:
    raw = os.getenv("DATABASE_URL", "").strip()
    return normalize_url(raw) if raw else None


def is_db_enabled() -> bool:
    return database_url() is not None


def normalize_url(raw: str) -> str:
    parts = urlsplit(raw)
    scheme = parts.scheme
    if scheme in ("postgres", "postgresql"):
        scheme = "postgresql+asyncpg"
    # libpq says `sslmode=`; asyncpg says `ssl=`. Translate so a URL copied
    # from the Azure portal works unchanged.
    query = [("ssl" if k == "sslmode" else k, v) for k, v in parse_qsl(parts.query)]
    return urlunsplit((scheme, parts.netloc, parts.path, urlencode(query), parts.fragment))


def get_engine() -> AsyncEngine:
    global _engine
    if _engine is None:
        url = database_url()
        if url is None:
            raise RuntimeError("DATABASE_URL is not set")
        # Small pool: the API is a single container today; Azure Postgres
        # connection limits are low on the smaller SKUs.
        _engine = create_async_engine(url, pool_size=5, max_overflow=5, pool_pre_ping=True)
    return _engine


def get_sessionmaker() -> async_sessionmaker[AsyncSession]:
    global _sessionmaker
    if _sessionmaker is None:
        _sessionmaker = async_sessionmaker(get_engine(), expire_on_commit=False)
    return _sessionmaker


async def dispose_engine() -> None:
    global _engine, _sessionmaker
    if _engine is not None:
        await _engine.dispose()
    _engine = None
    _sessionmaker = None
