"""Engine, session and declarative base."""

from __future__ import annotations

from collections.abc import Iterator
from functools import lru_cache

from mckesson_db import create_db_engine, create_session_factory
from sqlalchemy import Engine, create_engine
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from .config import get_settings


class Base(DeclarativeBase):
    pass


def make_engine(url: str) -> Engine:
    return create_engine(url, pool_pre_ping=True)


@lru_cache
def get_access_engine() -> AsyncEngine:
    """The async engine that reads who may do what (``mckesson_db.access`` is async). Small: it
    serves one short permission query per request."""
    return create_db_engine(
        get_settings().raw_database_url, application_name="onboard-rules", pool_size=2
    )


def access_sessions() -> async_sessionmaker[AsyncSession]:
    return create_session_factory(get_access_engine())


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

    The rule tables are created by packages/python/mckesson-onboard-db (migration 0010), not here:
    creating them from the models would skip the triggers and CHECKs the migration adds.
    """
    from sqlalchemy import inspect

    from .models import CONFIG_SCHEMA

    eng = engine or get_engine()
    insp = inspect(eng)
    for table in ("rule", "rule_version", "config_change_log"):
        if not insp.has_table(table, schema=CONFIG_SCHEMA):
            raise RuntimeError(
                f"{CONFIG_SCHEMA}.{table} does not exist. Apply "
                "packages/python/mckesson-onboard-db (alembic upgrade head) before starting the "
                "rules service."
            )
