"""Shared fixtures for both code bases in this service.

- `app` (rules store, PostgreSQL + Alembic): unit tests never touch a real
  database. Integration tests (tests/integration) run against the PostgreSQL
  database named by TEST_DATABASE_URL and are skipped when it is unset. That
  database is WIPED (downgraded to base) — never point it at anything but a
  throwaway database.
- `onboard_rules` (rule API): tests run on an empty in-memory SQLite database
  (the `client` fixture below); no external database needed.
"""

from __future__ import annotations

import uuid
from collections.abc import Callable, Iterator
from pathlib import Path

import pytest
from app.config import Settings, get_settings
from fastapi.testclient import TestClient
from onboard_rules import models  # noqa: F401  (register tables)
from onboard_rules.db import Base, get_session
from onboard_rules.main import app
from sqlalchemy import create_engine, event
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

SERVICE_ROOT = Path(__file__).resolve().parent.parent

# Port 1 on loopback: connection refused immediately — a real "Postgres is
# down" condition without waiting on a timeout.
UNREACHABLE_DATABASE_URL = "postgresql://nobody:nothing@127.0.0.1:1/unreachable"

SettingsFactory = Callable[[str], Settings]

# onboard_rules: placeholder identity headers.
AUTHOR = {"X-Actor": "alex", "X-Actor-Role": "author"}
OTHER_AUTHOR = {"X-Actor": "blake", "X-Actor-Role": "author"}
REVIEWER = {"X-Actor": "riley", "X-Actor-Role": "reviewer"}


# --- app (rules store) -------------------------------------------------------


@pytest.fixture(autouse=True)
def _isolate_env(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """Never let a developer's .env / DATABASE_URL leak into a test."""
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.chdir(SERVICE_ROOT)
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


@pytest.fixture
def make_settings() -> SettingsFactory:
    def factory(database_url: str) -> Settings:
        return Settings(
            _env_file=None,
            database_url=database_url,
            log_format="pretty",
            db_connect_timeout_seconds=2.0,
        )

    return factory


@pytest.fixture
def unreachable_settings(make_settings: SettingsFactory) -> Settings:
    return make_settings(UNREACHABLE_DATABASE_URL)


# --- onboard_rules (rule API) ------------------------------------------------


SYSTEM_USER_UID = "ffffffff-ffff-ffff-ffff-ffffffffffff"
# Test users: the author and the reviewer must be different accounts, as in production.
TEST_USERS = ("alex", "blake", "riley")


def _attach_schemas(engine: Engine) -> None:
    """SQLite has no schemas: attach `config` and `onboard` as separate in-memory databases."""

    @event.listens_for(engine, "connect")
    def _on_connect(dbapi_conn, _record) -> None:  # type: ignore[no-untyped-def]
        cur = dbapi_conn.cursor()
        cur.execute("ATTACH DATABASE ':memory:' AS config")
        cur.execute("ATTACH DATABASE ':memory:' AS onboard")
        cur.close()


def _create_onboard_users(engine: Engine) -> None:
    """The onboard."user rows the rule API resolves actors to (a reduced copy of the real table)."""
    with engine.begin() as conn:
        conn.exec_driver_sql(
            'CREATE TABLE onboard."user" (uid CHAR(32) PRIMARY KEY, user_type TEXT, '
            "email TEXT, display_name TEXT, status TEXT)"
        )
        rows = [(SYSTEM_USER_UID, "internal", "system@example.invalid", "System")]
        rows += [
            (str(uuid.uuid4()), "internal", f"{name}@example.invalid", name) for name in TEST_USERS
        ]
        for uid, kind, email, name in rows:
            conn.exec_driver_sql(
                'INSERT INTO onboard."user" VALUES (?, ?, ?, ?, ?)',
                (uuid.UUID(uid).hex, kind, email, name, "active"),
            )


@pytest.fixture
def client() -> Iterator[TestClient]:
    """The app on an empty in-memory SQLite database. The lifespan (seeding) is not run.

    tests/integration/conftest.py defines its own `client` (the rules store on
    PostgreSQL), which takes precedence for the tests in that folder.
    """
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,  # one shared connection for in-memory SQLite
    )
    _attach_schemas(engine)
    Base.metadata.create_all(engine)  # config.rule, config.rule_version, config.config_change_log
    _create_onboard_users(engine)
    maker = sessionmaker(bind=engine, expire_on_commit=False)

    def override() -> Iterator[Session]:
        with maker() as session:
            yield session

    app.dependency_overrides[get_session] = override
    yield TestClient(app)
    app.dependency_overrides.clear()
    engine.dispose()
