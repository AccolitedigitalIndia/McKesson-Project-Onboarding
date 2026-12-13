"""The operator import command refuses to run outside dev/qa, without a database or without a file."""

from __future__ import annotations

from pathlib import Path

import pytest

from session_login.import_cli import _async_url, main


def test_it_refuses_outside_dev_and_qa(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    f = tmp_path / "u.csv"
    f.write_text("x")
    monkeypatch.setenv("DATABASE_URL", "postgresql://x/y")
    for value in ("prod", "stage", "local", ""):
        monkeypatch.setenv("ENVIRONMENT", value)
        assert main([str(f)]) == 2
    monkeypatch.delenv("ENVIRONMENT")
    assert main([str(f)]) == 2


def test_it_needs_a_database_and_a_file(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setenv("ENVIRONMENT", "dev")
    f = tmp_path / "u.csv"
    f.write_text("x")
    monkeypatch.delenv("DATABASE_URL", raising=False)
    assert main([str(f)]) == 2
    monkeypatch.setenv("DATABASE_URL", "postgresql://x/y")
    assert main([str(tmp_path / "missing.csv")]) == 2
    assert main([]) == 2


def test_the_url_gets_the_async_driver() -> None:
    assert _async_url("postgresql://u:p@h/db") == "postgresql+asyncpg://u:p@h/db"
    assert _async_url("postgres://u@h/db") == "postgresql+asyncpg://u@h/db"
    assert _async_url("postgresql+asyncpg://u@h/db") == "postgresql+asyncpg://u@h/db"
