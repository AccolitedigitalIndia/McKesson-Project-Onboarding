"""The DB_* environment variables. No database: nothing here opens a connection."""

from __future__ import annotations

import inspect
from typing import Any

import pytest
from mckesson_db import (
    DbSettings,
    DbSettingsError,
    create_db_engine,
    create_db_engine_from_env,
    engine,
)


def read(**env: str) -> DbSettings:
    return DbSettings.from_env(application_name="svc", environ=env)


def test_nothing_set_gives_the_defaults_create_db_engine_has_always_used() -> None:
    settings = read()
    signature = inspect.signature(create_db_engine).parameters
    for name, value in settings.engine_kwargs().items():
        if name != "application_name":
            assert signature[name].default == value, name
    assert settings.application_name == "svc"


def test_every_variable_is_read() -> None:
    settings = read(
        DB_POOL_SIZE="12",
        DB_MAX_OVERFLOW="0",
        DB_POOL_TIMEOUT_SECONDS="2.5",
        DB_POOL_RECYCLE_SECONDS="600",
        DB_CONNECT_TIMEOUT_SECONDS="3",
        DB_STATEMENT_TIMEOUT_MS="5000",
        DB_IDLE_IN_TRANSACTION_TIMEOUT_MS="15000",
        DB_APPLICATION_NAME="bff-internal-batch",
    )
    assert settings == DbSettings(
        application_name="bff-internal-batch",
        pool_size=12,
        max_overflow=0,
        pool_timeout_seconds=2.5,
        pool_recycle_seconds=600,
        connect_timeout_seconds=3.0,
        statement_timeout_ms=5000,
        idle_in_transaction_timeout_ms=15000,
    )


def test_blank_values_count_as_unset() -> None:
    """An empty line in a .env file must not silently change anything."""
    assert read(DB_POOL_SIZE="", DB_STATEMENT_TIMEOUT_MS="  ", DB_APPLICATION_NAME="") == read()


def test_timeouts_accept_zero_and_none() -> None:
    settings = read(DB_STATEMENT_TIMEOUT_MS="0", DB_IDLE_IN_TRANSACTION_TIMEOUT_MS="None")
    assert settings.statement_timeout_ms == 0  # PostgreSQL: disabled
    assert settings.idle_in_transaction_timeout_ms is None  # not sent: server's value applies


@pytest.mark.parametrize(
    ("name", "value", "complaint"),
    [
        ("DB_POOL_SIZE", "abc", "whole number"),
        ("DB_POOL_SIZE", "0", "at least 1"),
        ("DB_POOL_SIZE", "2.5", "whole number"),
        ("DB_MAX_OVERFLOW", "-1", "at least 0"),
        ("DB_POOL_TIMEOUT_SECONDS", "0", "greater than 0"),
        ("DB_POOL_TIMEOUT_SECONDS", "nan", "greater than 0"),
        ("DB_POOL_TIMEOUT_SECONDS", "soon", "number of seconds"),
        ("DB_POOL_RECYCLE_SECONDS", "0", "at least 1"),
        ("DB_CONNECT_TIMEOUT_SECONDS", "-3", "greater than 0"),
        ("DB_STATEMENT_TIMEOUT_MS", "-1", "0 or more"),
        ("DB_STATEMENT_TIMEOUT_MS", "30s", "milliseconds"),
        ("DB_IDLE_IN_TRANSACTION_TIMEOUT_MS", "off", "milliseconds"),
        ("DB_APPLICATION_NAME", "x" * 64, "at most 63"),
        ("DB_POOL_TIMEOUT_SECONDS", "inf", "greater than 0"),
        ("DB_CONNECT_TIMEOUT_SECONDS", "1e999", "greater than 0"),
        ("DB_STATEMENT_TIMEOUT_MS", "3000000000", "at most 2147483647"),
        ("DB_IDLE_IN_TRANSACTION_TIMEOUT_MS", "2147483648", "at most 2147483647"),
        ("DB_POOL_SIZE", "1_0", "whole number"),
        ("DB_POOL_SIZE", "١٠", "whole number"),  # Arabic-Indic digits
        ("DB_STATEMENT_TIMEOUT_MS", "1_000", "milliseconds"),
        ("DB_STATEMENT_TIMEOUT_MS", "5   # connections kept open", "milliseconds"),
    ],
)
def test_a_bad_value_is_rejected_and_names_the_variable(
    name: str, value: str, complaint: str
) -> None:
    with pytest.raises(DbSettingsError, match=name) as caught:
        read(**{name: value})
    assert complaint in str(caught.value)


def test_the_application_name_limit_counts_bytes_not_characters() -> None:
    with pytest.raises(DbSettingsError, match="DB_APPLICATION_NAME"):
        read(DB_APPLICATION_NAME="é" * 40)  # 40 characters, 80 bytes


def test_settings_reach_the_engine(monkeypatch: pytest.MonkeyPatch) -> None:
    captured: dict[str, Any] = {}

    def spy(url: str, **kwargs: Any) -> object:
        captured.update(kwargs)
        return object()

    for name, value in {
        "DB_POOL_SIZE": "9",
        "DB_STATEMENT_TIMEOUT_MS": "1234",
        "DB_IDLE_IN_TRANSACTION_TIMEOUT_MS": "none",
    }.items():
        monkeypatch.setenv(name, value)
    monkeypatch.setattr(engine, "_create_async_engine", spy)

    create_db_engine_from_env("postgresql://u:p@h/db", application_name="svc")

    assert captured["pool_size"] == 9
    server = captured["connect_args"]["server_settings"]
    assert server["application_name"] == "svc"
    assert server["statement_timeout"] == "1234"
    assert "idle_in_transaction_session_timeout" not in server  # "none": not sent


def test_a_bad_variable_stops_engine_creation(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DB_POOL_SIZE", "many")
    with pytest.raises(DbSettingsError, match="DB_POOL_SIZE"):
        create_db_engine_from_env("postgresql://u:p@h/db", application_name="svc")
