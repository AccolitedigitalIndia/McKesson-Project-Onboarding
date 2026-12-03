"""The engine and session helpers. No database: nothing here opens a connection."""

from __future__ import annotations

from typing import Any

import pytest
from mckesson_db import create_db_engine, create_session_factory, engine, normalize_url
from sqlalchemy.ext.asyncio import AsyncSession


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("postgresql://u:p@h:5432/db", "postgresql+asyncpg://u:p@h:5432/db"),
        ("postgres://u:p@h/db", "postgresql+asyncpg://u:p@h/db"),
        ("postgresql+asyncpg://u:p@h/db", "postgresql+asyncpg://u:p@h/db"),
        ("  postgresql://u:p@h/db  ", "postgresql+asyncpg://u:p@h/db"),
        # libpq's sslmode is asyncpg's ssl
        ("postgresql://u:p@h/db?sslmode=require", "postgresql+asyncpg://u:p@h/db?ssl=require"),
        (
            "postgres://u:p@h/db?sslmode=require&x=1",
            "postgresql+asyncpg://u:p@h/db?ssl=require&x=1",
        ),
        (
            "postgresql+asyncpg://u:p@h/db?sslmode=require",
            "postgresql+asyncpg://u:p@h/db?ssl=require",
        ),
        # anything else is returned exactly as given
        ("postgresql+psycopg://u:p@h/db", "postgresql+psycopg://u:p@h/db"),
        ("sqlite+aiosqlite:///x.db", "sqlite+aiosqlite:///x.db"),
    ],
)
def test_normalize_url(raw: str, expected: str) -> None:
    assert normalize_url(raw) == expected


def test_create_db_engine_applies_the_protective_defaults(monkeypatch: pytest.MonkeyPatch) -> None:
    captured: dict[str, Any] = {}

    def spy(url: str, **kwargs: Any) -> object:
        captured["url"] = url
        captured.update(kwargs)
        return object()

    monkeypatch.setattr(engine, "_create_async_engine", spy)
    create_db_engine("postgresql://u:p@h/db?sslmode=require", application_name="bff-internal")

    assert captured["url"] == "postgresql+asyncpg://u:p@h/db?ssl=require"
    assert captured["pool_pre_ping"] is True  # a dead connection is replaced, not handed out
    assert captured["hide_parameters"] is True  # bound values (emails, names) never reach logs
    assert captured["pool_recycle"] == 1800
    assert captured["pool_timeout"] == 10
    assert (captured["pool_size"], captured["max_overflow"]) == (5, 5)
    connect_args = captured["connect_args"]
    assert connect_args["timeout"] == 10
    assert connect_args["server_settings"] == {
        "application_name": "bff-internal",
        "statement_timeout": "30000",
        "idle_in_transaction_session_timeout": "60000",
    }


def test_create_db_engine_defaults_can_be_overridden(monkeypatch: pytest.MonkeyPatch) -> None:
    captured: dict[str, Any] = {}
    monkeypatch.setattr(engine, "_create_async_engine", lambda url, **kw: captured.update(kw))
    create_db_engine(
        "postgresql://u:p@h/db",
        application_name="job",
        pool_size=1,
        max_overflow=0,
        statement_timeout_ms=0,  # 0 disables the server-side timeout
        idle_in_transaction_timeout_ms=0,
    )
    assert (captured["pool_size"], captured["max_overflow"]) == (1, 0)
    settings = captured["connect_args"]["server_settings"]
    assert settings["statement_timeout"] == "0"
    assert settings["idle_in_transaction_session_timeout"] == "0"


def test_create_db_engine_does_not_connect() -> None:
    # No server listens here: building the engine must still succeed (it connects lazily).
    eng = create_db_engine("postgresql://u:p@127.0.0.1:1/db", application_name="test")
    assert eng.dialect.driver == "asyncpg"
    assert eng.sync_engine.pool.size() == 5  # type: ignore[attr-defined]


def test_sessions_keep_attributes_after_commit() -> None:
    eng = create_db_engine("postgresql://u:p@127.0.0.1:1/db", application_name="test")
    factory = create_session_factory(eng)
    session = factory()
    assert isinstance(session, AsyncSession)
    assert session.sync_session.expire_on_commit is False


def test_blank_query_values_are_kept() -> None:
    url = "postgresql://u:p@h/db?application_name=&sslmode=require"
    assert normalize_url(url) == "postgresql+asyncpg://u:p@h/db?application_name=&ssl=require"


def test_a_url_that_sets_both_ssl_and_sslmode_is_rejected() -> None:
    with pytest.raises(ValueError, match="both ssl and sslmode"):
        normalize_url("postgresql://u:p@h/db?ssl=require&sslmode=disable")


@pytest.mark.parametrize(
    "parameter", ["channel_binding", "connect_timeout", "sslrootcert", "options"]
)
def test_libpq_only_parameters_are_rejected_with_their_name(parameter: str) -> None:
    with pytest.raises(ValueError, match=parameter):
        normalize_url(f"postgresql://u:p@h/db?{parameter}=x")


def test_timeouts_can_be_left_to_the_server(monkeypatch: pytest.MonkeyPatch) -> None:
    """None sends no startup parameter (needed behind a pooler in transaction mode)."""
    captured: dict[str, Any] = {}
    monkeypatch.setattr(engine, "_create_async_engine", lambda url, **kw: captured.update(kw))
    create_db_engine(
        "postgresql://u:p@h/db",
        application_name="svc",
        statement_timeout_ms=None,
        idle_in_transaction_timeout_ms=None,
    )
    assert captured["connect_args"]["server_settings"] == {"application_name": "svc"}
