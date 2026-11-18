"""Alembic environment — async engine, URL from DATABASE_URL.

Run from the service directory (`alembic.ini` puts `src/` on sys.path):

    poetry run alembic upgrade head
    poetry run alembic revision --autogenerate -m "add widgets" --rev-id 0002
    poetry run alembic check        # fails on model/migration drift (CHECK constraints excepted)
"""

from __future__ import annotations

import asyncio
import logging.config

import app.db.models  # noqa: F401  (registers every model on Base.metadata)
from alembic import context
from app.config import DatabaseSettings
from app.db.base import Base
from app.db.engine import database_url
from sqlalchemy.engine import Connection
from sqlalchemy.ext.asyncio import create_async_engine
from sqlalchemy.pool import NullPool

config = context.config
if config.config_file_name is not None and config.attributes.get("configure_logging", True):
    logging.config.fileConfig(config.config_file_name, disable_existing_loggers=False)

target_metadata = Base.metadata


def _settings() -> DatabaseSettings:
    # Fresh Settings (not the cached get_settings()) so the URL always
    # reflects the current environment — matters for tests that point
    # migrations at a throwaway database.
    return DatabaseSettings()


def _configure(**kwargs: object) -> None:
    context.configure(
        target_metadata=target_metadata,
        compare_type=True,
        compare_server_default=True,
        **kwargs,  # type: ignore[arg-type]
    )


def run_migrations_offline() -> None:
    _configure(
        url=database_url(_settings()), literal_binds=True, dialect_opts={"paramstyle": "named"}
    )
    with context.begin_transaction():
        context.run_migrations()


def _run(connection: Connection) -> None:
    _configure(connection=connection)
    with context.begin_transaction():
        context.run_migrations()


async def run_migrations_online() -> None:
    settings = _settings()
    # NullPool: a migration is a one-shot process; don't keep connections.
    # The connect timeout makes an unreachable host fail fast instead of
    # hanging the release step for the OS TCP timeout.
    engine = create_async_engine(
        database_url(settings),
        poolclass=NullPool,
        connect_args={"timeout": settings.db_connect_timeout_seconds},
    )
    try:
        async with engine.connect() as connection:
            await connection.run_sync(_run)
    finally:
        await engine.dispose()


if context.is_offline_mode():
    run_migrations_offline()
else:
    asyncio.run(run_migrations_online())
