"""Alembic environment — async engine, URL from DATABASE_URL.

This service owns the `decision_service` Postgres schema and nothing else. Its
version table lives inside that schema, so it never collides with the default
`public.alembic_version` of other services on the shared instance (same approach
as services/onboard-rules, docs/migration-ownership.md).

Run from the service directory (`alembic.ini` puts `src/` on sys.path):

    poetry run alembic upgrade head
    poetry run alembic revision --autogenerate -m "add widgets" --rev-id 0002
    poetry run alembic check        # fails on model/migration drift (CHECK constraints excepted)

Use a direct (non-pooled) connection: the advisory lock below is a session
lock, which a transaction-mode pooler such as pgBouncer does not preserve.
"""

from __future__ import annotations

import asyncio
import logging.config
from typing import Any

import app.db.models  # noqa: F401  (registers every model on Base.metadata)
from alembic import context
from app.config import Settings
from app.db.base import SCHEMA, Base
from app.db.engine import database_url
from sqlalchemy import text
from sqlalchemy.engine import Connection
from sqlalchemy.ext.asyncio import create_async_engine
from sqlalchemy.pool import NullPool

# Arbitrary constant: every onboard-decision-service migration run serializes on this key.
ADVISORY_LOCK_KEY = 7_201_903_002

config = context.config
if config.config_file_name is not None and config.attributes.get("configure_logging", True):
    logging.config.fileConfig(config.config_file_name, disable_existing_loggers=False)

target_metadata = Base.metadata


def _settings() -> Settings:
    # Fresh Settings (not the cached get_settings()) so the URL always
    # reflects the current environment — matters for tests that point
    # migrations at a throwaway database.
    return Settings()


def include_name(name: str | None, type_: str, parent_names: Any) -> bool:
    # The database is shared: only look at this service's schema, so
    # `alembic check` never reports other services' tables as drift.
    if type_ == "schema":
        return name == SCHEMA
    return True


def _configure(**kwargs: object) -> None:
    context.configure(
        target_metadata=target_metadata,
        version_table_schema=SCHEMA,
        include_schemas=True,
        include_name=include_name,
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
    # Session-level lock so two instances cannot migrate at once. The schema
    # must exist before Alembic creates its version table inside it.
    connection.execute(text("SELECT pg_advisory_lock(:key)"), {"key": ADVISORY_LOCK_KEY})
    connection.execute(text(f"CREATE SCHEMA IF NOT EXISTS {SCHEMA}"))
    connection.commit()
    try:
        _configure(connection=connection)
        with context.begin_transaction():
            context.run_migrations()
        connection.commit()
    finally:
        connection.rollback()
        connection.execute(text("SELECT pg_advisory_unlock(:key)"), {"key": ADVISORY_LOCK_KEY})
        connection.commit()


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
