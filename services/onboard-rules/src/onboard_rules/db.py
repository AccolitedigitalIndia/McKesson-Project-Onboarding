"""Engine, session and declarative base."""

from __future__ import annotations

from collections.abc import Iterator
from functools import lru_cache

from sqlalchemy import Engine, create_engine
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from .config import get_settings


class Base(DeclarativeBase):
    pass


def make_engine(url: str) -> Engine:
    if url.startswith("sqlite"):
        return create_engine(url, connect_args={"check_same_thread": False})
    return create_engine(url, pool_pre_ping=True)


@lru_cache
def get_engine() -> Engine:
    return make_engine(get_settings().database_url)


@lru_cache
def _sessionmaker() -> sessionmaker[Session]:
    return sessionmaker(bind=get_engine(), expire_on_commit=False)


def get_session() -> Iterator[Session]:
    """FastAPI dependency: one session per request."""
    with _sessionmaker()() as session:
        yield session


def init_db(engine: Engine | None = None) -> None:
    """Fail fast if the config schema is not there.

    The rule tables are created by packages/python/db-migrations (migration 0010), not here:
    creating them from the models would skip the triggers and CHECKs the migration adds.
    """
    from sqlalchemy import inspect

    from .models import CONFIG_SCHEMA

    eng = engine or get_engine()
    insp = inspect(eng)
    for table in ("rule", "rule_version", "config_change_log"):
        if not insp.has_table(table, schema=CONFIG_SCHEMA):
            raise RuntimeError(
                f"{CONFIG_SCHEMA}.{table} does not exist. Apply packages/python/db-migrations "
                "(alembic upgrade head) before starting the rules service."
            )
