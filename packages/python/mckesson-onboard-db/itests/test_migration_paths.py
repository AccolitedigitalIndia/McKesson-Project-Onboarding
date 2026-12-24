# ruff: noqa: E501
"""How the migrations get a database from one state to another."""

from __future__ import annotations

import os
import re
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine
from testing.helpers import (
    MODULE_ROOT,
    alembic,
    scalar,
    sync_url,
    wipe_database,
)


def _script_head() -> str:
    """The newest migration, read from the migration files so a branch that adds one does not edit this test."""
    from alembic.config import Config
    from alembic.script import ScriptDirectory

    config = Config(str(MODULE_ROOT / "alembic.ini"))
    config.set_main_option("script_location", str(MODULE_ROOT / "migrations"))
    return ScriptDirectory.from_config(config).get_current_head() or ""


# The newest migration: a database at head reports it in alembic_version.
HEAD = _script_head()


async def test_downgrade_removes_the_schema_and_upgrade_restores_it(engine: AsyncEngine) -> None:
    alembic("downgrade", "base")
    async with engine.connect() as c:
        assert await scalar(c, "SELECT count(*) FROM pg_namespace WHERE nspname = 'onboard'") == 0
    alembic("upgrade", "head")
    async with engine.connect() as c:
        assert await scalar(c, "SELECT count(*) FROM onboard.tenant") == 4


def test_there_is_exactly_one_head() -> None:
    """Two heads mean two branches of history, which must be merged before release."""
    from alembic.config import Config
    from alembic.script import ScriptDirectory

    config = Config(str(MODULE_ROOT / "alembic.ini"))
    config.set_main_option("script_location", str(MODULE_ROOT / "migrations"))
    assert len(ScriptDirectory.from_config(config).get_heads()) == 1


async def test_upgrading_twice_changes_nothing(engine: AsyncEngine) -> None:
    alembic("upgrade", "head")
    alembic("upgrade", "head")
    async with engine.connect() as c:
        assert await scalar(c, "SELECT version_num FROM alembic_version") == HEAD
        assert await scalar(c, "SELECT count(*) FROM onboard.tenant") == 4


async def test_a_database_at_an_archived_revision_is_refused_with_a_clear_message(
    engine: AsyncEngine,
) -> None:
    """A database behind the baseline (its alembic_version is a revision now in archive/) is told how to proceed."""
    import pytest

    async with engine.begin() as c:
        await c.execute(text("UPDATE alembic_version SET version_num = 'WFV22_0001'"))
    try:
        with pytest.raises(AssertionError, match="not in this chain"):
            alembic("upgrade", "head")
    finally:
        async with engine.begin() as c:
            await c.execute(text("UPDATE alembic_version SET version_num = :v"), {"v": HEAD})


async def test_a_database_with_an_older_schema_at_a_kept_revision_is_refused(
    engine: AsyncEngine,
) -> None:
    """Left at a revision that is still in the chain but with the schema of before the baseline: refused.
    A database with the whole schema, stamped back for a release retry, is not."""
    import pytest

    async with engine.begin() as c:
        await c.execute(text("UPDATE alembic_version SET version_num = 'WFR_0003'"))
        await c.execute(
            text("ALTER TABLE config.event_definition RENAME COLUMN dedupe_rule TO dedupe_rule_x")
        )
    try:
        with pytest.raises(AssertionError, match="older than the baseline"):
            alembic("upgrade", "head")
    finally:
        async with engine.begin() as c:
            await c.execute(
                text(
                    "ALTER TABLE config.event_definition RENAME COLUMN dedupe_rule_x TO dedupe_rule"
                )
            )
            await c.execute(text("UPDATE alembic_version SET version_num = :v"), {"v": HEAD})


async def test_every_migration_can_be_undone_and_redone(engine: AsyncEngine) -> None:
    """All the way down to an empty database, then all the way back up."""
    alembic("downgrade", "base")
    async with engine.connect() as c:
        assert await scalar(c, "SELECT count(*) FROM pg_namespace WHERE nspname = 'onboard'") == 0
        assert (
            await scalar(
                c, "SELECT count(*) FROM information_schema.tables WHERE table_name = 'customers'"
            )
            == 0
        )
    alembic("upgrade", "head")
    async with engine.connect() as c:
        assert await scalar(c, "SELECT version_num FROM alembic_version") == HEAD


async def test_concurrent_upgrades_are_serialised_by_the_advisory_lock(engine: AsyncEngine) -> None:
    """Three runs at once on an empty database, as when a migrate Job has several pods or two
    developers start together. Without the lock they race to create the same tables and one fails."""
    await wipe_database()
    command = [sys.executable, "-m", "alembic", "-c", "alembic.ini", "upgrade", "head"]
    env = {**os.environ, "DATABASE_URL": sync_url(), "ENVIRONMENT": "dev", "PWLOGIN_SEED": "off"}
    # Output goes to files, not pipes: nobody reads a pipe until the run is over, and a run that
    # fills the pipe buffer (a full upgrade logs a lot) blocks while holding the migration lock,
    # so the other runs wait for it until their lock timeout.
    with tempfile.TemporaryDirectory() as tmp:
        logs = [Path(tmp) / f"run{i}.log" for i in range(3)]
        handles = [log.open("w", encoding="utf-8") for log in logs]
        runs = [
            subprocess.Popen(
                command, cwd=MODULE_ROOT, env=env, text=True, stdout=h, stderr=subprocess.STDOUT
            )
            for h in handles
        ]
        try:
            for run in runs:
                run.wait(timeout=600)
        finally:
            for run in runs:  # never leave a child behind if the wait above times out
                if run.poll() is None:
                    run.kill()
            for h in handles:
                h.close()
        outputs = [log.read_text(encoding="utf-8") for log in logs]
    assert [run.returncode for run in runs] == [0, 0, 0], "\n---\n".join(outputs)
    async with engine.connect() as c:
        assert await scalar(c, "SELECT version_num FROM alembic_version") == HEAD
        assert await scalar(c, "SELECT count(*) FROM onboard.tenant") == 4


async def test_a_stuck_lock_makes_a_run_fail_instead_of_hanging(engine: AsyncEngine) -> None:
    """If another session holds the migration lock, a run gives up after the timeout (here 2 s)
    with a clear message, so a stuck session cannot hold every migrate pod forever."""
    await wipe_database()
    env_py = (MODULE_ROOT / "migrations" / "env.py").read_text(encoding="utf-8")
    found = re.search(r"MIGRATION_LOCK_KEY = ([0-9_]+)", env_py)
    assert found, "MIGRATION_LOCK_KEY not found in env.py"
    key = int(found.group(1).replace("_", ""))
    command = [sys.executable, "-m", "alembic", "-c", "alembic.ini", "upgrade", "head"]
    env = {
        **os.environ,
        "DATABASE_URL": sync_url(),
        "ENVIRONMENT": "dev",
        "PWLOGIN_SEED": "off",
        "MIGRATION_LOCK_TIMEOUT_SECONDS": "2",
    }

    async with engine.connect() as holder:
        await holder.execute(text("SELECT pg_advisory_lock(:k)"), {"k": key})  # held until unlocked
        try:
            started = time.monotonic()
            blocked = subprocess.run(
                command, cwd=MODULE_ROOT, env=env, capture_output=True, text=True, timeout=120
            )
            elapsed = time.monotonic() - started
        finally:
            await holder.execute(text("SELECT pg_advisory_unlock(:k)"), {"k": key})

    assert blocked.returncode != 0
    assert "lock timeout" in (blocked.stdout + blocked.stderr).lower()
    assert elapsed < 60, f"took {elapsed:.0f}s: the timeout did not stop it"
    alembic("upgrade", "head")  # and once the lock is free the same run succeeds
    async with engine.connect() as c:
        assert await scalar(c, "SELECT version_num FROM alembic_version") == HEAD


def _alembic_result(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-m", "alembic", "-c", "alembic.ini", *args],
        cwd=MODULE_ROOT,
        env={**os.environ, "DATABASE_URL": sync_url(), "ENVIRONMENT": "dev", "PWLOGIN_SEED": "off"},
        capture_output=True,
        text=True,
    )


