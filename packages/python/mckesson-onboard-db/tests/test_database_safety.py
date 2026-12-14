"""The guard that stops the integration tests wiping a database that is not a throwaway one."""

from __future__ import annotations

import os
import subprocess
import sys

import pytest
from testing.helpers import MODULE_ROOT, assert_throwaway_database


def test_a_database_named_for_testing_is_accepted(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("DATABASE_URL", raising=False)
    assert_throwaway_database("postgresql://postgres:postgres@127.0.0.1:5441/migrations_test")
    assert_throwaway_database("postgresql://u:p@h/Test_Db")


@pytest.mark.parametrize("name", ["mckesson", "customers", "postgres", ""])
def test_any_other_database_name_is_refused(name: str, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("DATABASE_URL", raising=False)
    with pytest.raises(RuntimeError, match="must contain 'test'"):
        assert_throwaway_database(f"postgresql://u:p@h:5432/{name}")


def test_the_applications_own_database_is_refused_even_if_it_says_test(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("DATABASE_URL", "postgresql://app:secret@127.0.0.1:5441/shared_test")
    with pytest.raises(RuntimeError, match="same database as DATABASE_URL"):
        assert_throwaway_database("postgresql://other:pw@127.0.0.1:5441/shared_test")
    # a different database on the same server is fine
    assert_throwaway_database("postgresql://other:pw@127.0.0.1:5441/migrations_test")


def test_a_unit_only_run_never_connects_to_a_database() -> None:
    """Run the unit tests in a child process whose TEST_DATABASE_URL points at nothing. If any of
    them (or an autouse fixture) tried to reach a database, the child would fail."""
    nowhere = "postgresql://x:y@127.0.0.1:1/unreachable_test"
    env = {**os.environ, "TEST_DATABASE_URL": nowhere, "MIGRATION_TEST_DATABASE_URL": nowhere}
    command = [sys.executable, "-m", "pytest", "tests", "-q", "-p", "no:cacheprovider"]
    command += ["-k", "not a_unit_only_run"]  # not this test again: it would recurse
    result = subprocess.run(
        command, cwd=MODULE_ROOT, env=env, capture_output=True, text=True, timeout=120
    )
    assert result.returncode == 0, result.stdout + result.stderr
