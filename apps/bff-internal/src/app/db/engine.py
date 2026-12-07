"""The service's database engine and session factory, from `DATABASE_URL`.

Built with the shared `mckesson_db` helpers so this service gets the same protections as every
other one (connection checks and recycling, server-side statement and idle-transaction timeouts,
no bound parameters in logs). Accepts the usual URL forms (`postgresql://...`,
`postgresql+asyncpg://...`, `?sslmode=require`); see `mckesson_db.normalize_url`.

The pool size and timeouts come from the `DB_*` environment variables (see
`mckesson_db.settings`; defaults apply when they are unset). `check_db_configuration()` validates
all of it at startup so a typo stops the deploy, not the first request.

The engine is created on first use, so importing this module never connects.
"""

from __future__ import annotations

import os

from mckesson_db import (
    DbSettings,
    create_db_engine,
    create_session_factory,
    normalize_url,
)
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

APPLICATION_NAME = "bff-internal"

_settings: DbSettings | None = None

_engine: AsyncEngine | None = None
_sessionmaker: async_sessionmaker[AsyncSession] | None = None


def database_url() -> str | None:
    return os.getenv("DATABASE_URL", "").strip() or None


def is_db_enabled() -> bool:
    return database_url() is not None


def check_db_configuration() -> None:
    """Fail fast on a bad DATABASE_URL or DB_* value. Does nothing when no database is configured.

    Raises `ValueError` (`DbSettingsError` is one); the message names the variable, never a value
    that could be a secret.
    """
    url = database_url()
    if url is None:
        return
    normalize_url(url)
    global _settings
    # Kept, so the engine is built from exactly the values validated here.
    _settings = DbSettings.from_env(application_name=APPLICATION_NAME)


def get_sessionmaker() -> async_sessionmaker[AsyncSession]:
    global _engine, _sessionmaker
    if _sessionmaker is None:
        url = database_url()
        if url is None:
            raise RuntimeError("DATABASE_URL is not set")
        settings = _settings or DbSettings.from_env(application_name=APPLICATION_NAME)
        _engine = create_db_engine(url, **settings.engine_kwargs())
        _sessionmaker = create_session_factory(_engine)
    return _sessionmaker


def get_engine() -> AsyncEngine:
    """The engine behind `get_sessionmaker()` (the shared sign-in test helpers use it)."""
    get_sessionmaker()
    assert _engine is not None
    return _engine


async def dispose_engine() -> None:
    global _engine, _sessionmaker, _settings
    engine = _engine
    _engine = None
    _sessionmaker = None
    _settings = None
    if engine is not None:
        await engine.dispose()
