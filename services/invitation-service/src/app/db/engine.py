"""Async SQLAlchemy engine construction and the database health probe.

The engine is created once per application (in the FastAPI lifespan, see
`app.main`) and stored on `app.state` — no module-level globals, so tests can
build several apps against different databases in one process.

Accepted `DATABASE_URL` forms (all normalized to the asyncpg driver), same
rules as `apps/bff-customer/src/app/db/engine.py`:
    postgresql://user:pass@host:5432/db
    postgresql+asyncpg://user:pass@host:5432/db
    postgresql://...?sslmode=require     (libpq spelling used by Azure docs)
"""

from __future__ import annotations

import asyncio
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from sqlalchemy import text
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.pool import NullPool

from app.config import DatabaseSettings


def normalize_url(raw: str) -> str:
    parts = urlsplit(raw.strip())
    scheme = parts.scheme
    if scheme in ("postgres", "postgresql"):
        scheme = "postgresql+asyncpg"
    if scheme != "postgresql+asyncpg":
        raise ValueError(f"DATABASE_URL must be a PostgreSQL URL, got scheme {parts.scheme!r}")
    # libpq says `sslmode=`; asyncpg says `ssl=`. Translate so a URL copied
    # from the Azure portal works unchanged.
    query = [("ssl" if k == "sslmode" else k, v) for k, v in parse_qsl(parts.query)]
    return urlunsplit((scheme, parts.netloc, parts.path, urlencode(query), parts.fragment))


def database_url(settings: DatabaseSettings) -> str:
    return normalize_url(settings.database_url.get_secret_value())


def create_engine(settings: DatabaseSettings) -> AsyncEngine:
    return create_async_engine(
        database_url(settings),
        pool_size=settings.db_pool_size,
        max_overflow=settings.db_max_overflow,
        pool_timeout=settings.db_pool_timeout_seconds,
        # Validate pooled connections before use so a Postgres restart or
        # failover doesn't surface as an error on the next request.
        pool_pre_ping=True,
        connect_args={"timeout": settings.db_connect_timeout_seconds},
    )


def create_probe_engine(settings: DatabaseSettings) -> AsyncEngine:
    """Engine used only by /health: no pool, a fresh connection per probe.

    Deliberately separate from the request pool. If the probe shared it, a
    saturated pool (slow requests holding every connection) would make the
    probe wait for a slot, time out, and report a healthy database as
    unreachable — and the orchestrator would restart a replica exactly when
    capacity is needed.
    """
    return create_async_engine(
        database_url(settings),
        poolclass=NullPool,
        connect_args={"timeout": settings.db_connect_timeout_seconds},
    )


def create_sessionmaker(engine: AsyncEngine) -> async_sessionmaker[AsyncSession]:
    # expire_on_commit=False: objects stay readable after commit, which is
    # what a route needs to serialize the response. Async sessions cannot
    # lazy-load expired attributes (it would need implicit IO).
    return async_sessionmaker(engine, expire_on_commit=False)


async def check_database(engine: AsyncEngine, timeout_seconds: float) -> str | None:
    """Run `SELECT 1` within `timeout_seconds`.

    Returns None when healthy, otherwise the failure's exception class name
    (e.g. "InvalidPasswordError", "ConnectionRefusedError", "TimeoutError") for
    the log. Driver messages, which can contain hosts and usernames, are never
    returned, so they can't leak into an HTTP response.
    """
    try:
        async with asyncio.timeout(timeout_seconds):
            async with engine.connect() as conn:
                await conn.execute(text("SELECT 1"))
    except Exception as exc:
        # SQLAlchemy wraps driver errors; report the driver's class when present.
        cause = getattr(exc, "orig", None) or exc.__cause__ or exc
        return type(cause).__name__
    return None
