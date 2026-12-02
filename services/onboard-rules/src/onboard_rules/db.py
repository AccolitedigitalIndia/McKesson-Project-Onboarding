"""Engine, session and declarative base.

PostgreSQL: the tables live in the `rules_editor` schema and are created by Alembic
(`alembic upgrade head`), never by the app. Each connection's search_path is set to that
schema, so the models stay unqualified.

SQLite (local fallback, tests): the tables are created from the models on start-up.
"""

from __future__ import annotations

from collections.abc import Iterator
from functools import lru_cache

from sqlalchemy import Engine, create_engine, event
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from .config import get_settings

RULES_SCHEMA = "rules_editor"


class Base(DeclarativeBase):
    pass


def make_engine(url: str) -> Engine:
    if url.startswith("sqlite"):
        return create_engine(url, connect_args={"check_same_thread": False})
    engine = create_engine(url, pool_pre_ping=True)

    @event.listens_for(engine, "connect")
    def _use_rules_schema(dbapi_connection, _record) -> None:  # type: ignore[no-untyped-def]
        cursor = dbapi_connection.cursor()
        cursor.execute(f"SET search_path TO {RULES_SCHEMA}")
        cursor.close()
        # Commit, or the pool's rollback on check-in would undo the SET.
        dbapi_connection.commit()

    return engine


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
    """SQLite: create the tables. PostgreSQL: check that the migration has been applied."""
    from . import models  # noqa: F401  (register tables)

    engine = engine or get_engine()
    if engine.dialect.name == "sqlite":
        Base.metadata.create_all(engine)
        return
    with engine.connect() as conn:
        found = conn.exec_driver_sql(f"SELECT to_regclass('{RULES_SCHEMA}.rules')").scalar()
    if found is None:
        raise RuntimeError(
            f"{RULES_SCHEMA}.rules does not exist. Run `poetry run alembic upgrade head` "
            "in services/onboard-rules first."
        )
