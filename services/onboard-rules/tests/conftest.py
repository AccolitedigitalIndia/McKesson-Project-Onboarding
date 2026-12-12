"""Shared fixtures: the rule API on an empty in-memory SQLite database.

No external database is needed. Who may do what is not read from a database here: the app's
`permission_loader` is replaced by a table of test users (the real loader is
`onboard_rules.deps.load_actor_access`).
"""

from __future__ import annotations

import uuid
from collections.abc import Callable, Iterator

import pytest
from fastapi.testclient import TestClient
from onboard_rules import models  # noqa: F401  (register tables)
from onboard_rules.config import Settings
from onboard_rules.db import Base, get_session
from onboard_rules.deps import ActorAccess
from onboard_rules.main import create_app
from sqlalchemy import create_engine, event
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

SYSTEM_USER_UID = "ffffffff-ffff-ffff-ffff-ffffffffffff"

# One key per calling service, as in ONBOARD_RULES_TOKENS.
MCP_KEY = "m" * 32
BFF_KEY = "b" * 32
TOKENS = {"onboard-mcp": MCP_KEY, "bff-internal": BFF_KEY}

# Test users: the author and the reviewer are different accounts, as in production. The actor is
# always a user uid; the names are only for reading the tests.
ALEX = uuid.UUID("00000000-0000-0000-0000-00000000a1e0")  # author
BLAKE = uuid.UUID("00000000-0000-0000-0000-00000000b1a0")  # another author
RILEY = uuid.UUID("00000000-0000-0000-0000-0000000041e0")  # reviewer
READER = uuid.UUID("00000000-0000-0000-0000-0000000e4de0")  # may only read
DUAL = uuid.UUID("00000000-0000-0000-0000-0000000d0a10")  # holds both author and reviewer codes
DISABLED = uuid.UUID("00000000-0000-0000-0000-0000000d15ab")  # not an active staff user
UNKNOWN = uuid.UUID("00000000-0000-0000-0000-00000000dead")  # no onboard.user row at all

ACCESS: dict[uuid.UUID, ActorAccess] = {
    ALEX: ActorAccess(True, frozenset({"rules.edit"})),
    BLAKE: ActorAccess(True, frozenset({"rules.edit"})),
    RILEY: ActorAccess(True, frozenset({"rules.review"})),
    READER: ActorAccess(True, frozenset({"rules.review"})),
    DUAL: ActorAccess(True, frozenset({"rules.edit", "rules.review"})),
    DISABLED: ActorAccess(False, frozenset()),
}


def headers(actor: uuid.UUID | None, key: str | None = MCP_KEY) -> dict[str, str]:
    out: dict[str, str] = {}
    if key is not None:
        out["X-Service-Token"] = key
    if actor is not None:
        out["X-Actor-Uid"] = str(actor)
    return out


# Authors write through the MCP server; approving and rejecting is the staff BFF's alone.
AUTHOR = headers(ALEX)
OTHER_AUTHOR = headers(BLAKE)
REVIEWER = headers(RILEY, BFF_KEY)
READ = headers(READER)


async def fake_loader(user_uid: uuid.UUID) -> ActorAccess:
    return ACCESS.get(user_uid, ActorAccess(False, frozenset()))


def make_test_settings(tokens: dict[str, str] | None = None) -> Settings:
    return Settings(
        database_url="sqlite://",
        raw_database_url="sqlite://",
        environment="local",
        service_tokens=TOKENS if tokens is None else tokens,
    )


def _attach_schemas(engine: Engine) -> None:
    """SQLite has no schemas: attach `config` and `onboard` as separate in-memory databases."""

    @event.listens_for(engine, "connect")
    def _on_connect(dbapi_conn, _record) -> None:  # type: ignore[no-untyped-def]
        cur = dbapi_conn.cursor()
        cur.execute("ATTACH DATABASE ':memory:' AS config")
        cur.execute("ATTACH DATABASE ':memory:' AS onboard")
        cur.close()


def _create_onboard_users(engine: Engine) -> None:
    """The onboard."user rows the audit trail points at (a reduced copy of the real table)."""
    with engine.begin() as conn:
        conn.exec_driver_sql(
            'CREATE TABLE onboard."user" (uid CHAR(32) PRIMARY KEY, user_type TEXT, '
            "email TEXT, display_name TEXT, status TEXT)"
        )
        rows = [(uuid.UUID(SYSTEM_USER_UID), "System")] + [(u, str(u)) for u in ACCESS]
        for uid, name in rows:
            conn.exec_driver_sql(
                'INSERT INTO onboard."user" VALUES (?, ?, ?, ?, ?)',
                (uid.hex, "internal", f"{uid.hex}@example.invalid", name, "active"),
            )


ClientFactory = Callable[..., TestClient]


@pytest.fixture
def make_client() -> Iterator[ClientFactory]:
    """A factory: ``make_client(settings)`` gives a TestClient on a fresh in-memory database."""
    engines: list[Engine] = []

    def build(
        settings: Settings | None = None, default_headers: dict[str, str] | None = None
    ) -> TestClient:
        engine = create_engine(
            "sqlite://",
            connect_args={"check_same_thread": False},
            poolclass=StaticPool,  # one shared connection for in-memory SQLite
        )
        engines.append(engine)
        _attach_schemas(engine)
        Base.metadata.create_all(engine)  # config.rule, config.rule_version, config_change_log
        _create_onboard_users(engine)
        maker = sessionmaker(bind=engine, expire_on_commit=False)

        def override() -> Iterator[Session]:
            with maker() as session:
                yield session

        app = create_app(settings or make_test_settings())
        app.dependency_overrides[get_session] = override
        app.state.permission_loader = fake_loader
        return TestClient(app, headers=default_headers or {})

    yield build
    for engine in engines:
        engine.dispose()


@pytest.fixture
def client(make_client: ClientFactory) -> TestClient:
    """The app, with a read-only caller (the MCP key and READER) as the default headers."""
    return make_client(default_headers=READ)


@pytest.fixture
def bare_client(make_client: ClientFactory) -> TestClient:
    """The app with no default headers: the caller proves nothing."""
    return make_client()
