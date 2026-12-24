"""Alembic environment: async engine, URL from DATABASE_URL, models as the comparison target.

This module belongs to no service: it imports nothing from `apps/` or `services/`, so any service,
job or pipeline step can run it.

* The migrations are written by hand as DDL and never import the models (a migration is a frozen
  snapshot of one change). The models are only the *comparison target*: ``alembic check`` fails
  when the models and the migrated database disagree, so a model edit without a migration, or the
  reverse, cannot get merged (see ``mckesson_db.alembic_options`` for what is compared).
* ``alembic revision --autogenerate`` can draft a migration from a model change. Review it and
  turn it into explicit DDL; autogenerate does not see triggers, functions, check constraints or
  data.
* Concurrent runs (two pods of a migrate Job, two developers) are serialised by a PostgreSQL
  advisory lock taken inside the migration transaction: the second run waits, then finds the
  database already up to date. A run that cannot get its locks within
  MIGRATION_LOCK_TIMEOUT_SECONDS (default 120) fails rather than hanging.
"""

from __future__ import annotations

import asyncio
import os
from logging.config import fileConfig

from alembic import context
from alembic.util.exc import CommandError
from mckesson_db import models  # noqa: F401  (registers every table on Base.metadata)
from mckesson_db.alembic_options import COMPARE_OPTIONS
from mckesson_db.base import Base
from mckesson_db.engine import normalize_url
from sqlalchemy import text
from sqlalchemy.engine import Connection
from sqlalchemy.ext.asyncio import create_async_engine

config = context.config
if config.config_file_name is not None:
    # Keeps the application's own loggers when this runs in the same process (the tests).
    fileConfig(config.config_file_name, disable_existing_loggers=False)

target_metadata = Base.metadata

# Arbitrary constant: the bigint all migration runs agree to lock on.
MIGRATION_LOCK_KEY = 7_168_240_139_100_001

# A run that cannot get a lock within this time fails instead of waiting forever (a stuck session
# holding the advisory lock, or a table lock a DDL statement needs). Applies to the whole migration.
LOCK_TIMEOUT_SECONDS = int(os.getenv("MIGRATION_LOCK_TIMEOUT_SECONDS", "120"))
CONNECT_TIMEOUT_SECONDS = 10


def database_url() -> str:
    raw = os.getenv("DATABASE_URL", "").strip()
    if not raw:
        raise RuntimeError("DATABASE_URL is not set; cannot run migrations")
    return normalize_url(raw)


def run_migrations_offline() -> None:
    """Emit the SQL instead of running it (``alembic upgrade head --sql``)."""
    context.configure(
        url=database_url(), target_metadata=target_metadata, literal_binds=True, **COMPARE_OPTIONS
    )
    with context.begin_transaction():
        context.run_migrations()


# The last column the old chain added (DEDUPE_0001): a database that has it holds the whole baseline schema.
_LAST_OLD_SCHEMA_CHANGE = (
    "SELECT 1 FROM information_schema.columns WHERE table_schema = 'config' "
    "AND table_name = 'event_definition' AND column_name = 'dedupe_rule'"
)


def _refuse_a_database_behind_the_baseline(connection: Connection) -> None:
    """A clear message for a database that is behind the baseline, instead of a half-run upgrade.

    The revisions before the baseline are not in this chain (``migrations/archive/``). Two cases:

    * ``alembic_version`` names a revision that moved to the archive: Alembic would only say
      "Can't locate revision".
    * ``alembic_version`` names a revision that is still in the chain, but the schema is older than the
      baseline (it was left at, say, ``WFR_0003`` by the old chain): the data revisions that follow would
      run against a schema they do not expect. A database that is merely stamped back for a release retry
      has the whole schema and is let through.

    ``alembic stamp --purge`` is not refused: it is the way out.
    """
    if getattr(context.config.cmd_opts, "purge", False):
        return
    migration_context = context.get_context()
    current_heads = migration_context.get_current_heads()
    for current in current_heads:
        try:
            migration_context.script.get_revision(current)
        except CommandError:
            raise RuntimeError(
                f"alembic_version holds {current!r}, a revision that is not in this chain: the "
                "revisions before the baseline moved to migrations/archive/. Bring the database "
                "to WF24_0001 with the release that still has them, then run this again."
            ) from None
    if current_heads and connection.execute(text(_LAST_OLD_SCHEMA_CHANGE)).first() is None:
        raise RuntimeError(
            f"alembic_version holds {', '.join(current_heads)} but the schema is older than the "
            "baseline. Bring the database to WF24_0001 with the release that still has the old "
            "revisions, then run this again."
        )


def _run(connection: Connection) -> None:
    context.configure(connection=connection, target_metadata=target_metadata, **COMPARE_OPTIONS)
    with context.begin_transaction():
        # Local to this transaction (the third argument), so it never leaks to a pooled session.
        connection.execute(
            text("SELECT set_config('lock_timeout', :timeout, true)"),
            {"timeout": f"{LOCK_TIMEOUT_SECONDS}s"},
        )
        connection.execute(text("SELECT pg_advisory_xact_lock(:key)"), {"key": MIGRATION_LOCK_KEY})
        _refuse_a_database_behind_the_baseline(connection)
        context.run_migrations()


async def run_migrations_online() -> None:
    engine = create_async_engine(database_url(), connect_args={"timeout": CONNECT_TIMEOUT_SECONDS})
    try:
        async with engine.connect() as connection:
            await connection.run_sync(_run)
    finally:
        await engine.dispose()


if context.is_offline_mode():
    run_migrations_offline()
else:
    asyncio.run(run_migrations_online())
