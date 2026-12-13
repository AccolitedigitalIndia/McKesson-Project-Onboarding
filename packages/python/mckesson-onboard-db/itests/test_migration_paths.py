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
    DELETE_OTHER_USERS,
    MODULE_ROOT,
    OLD_ROOT_TENANT,
    PS_TENANT,
    ROOT_TENANT,
    SYSTEM_USER,
    alembic,
    link_tenant,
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
    alembic("downgrade", "0002")
    async with engine.connect() as c:
        assert await scalar(c, "SELECT count(*) FROM pg_namespace WHERE nspname = 'onboard'") == 0
    alembic("upgrade", "head")
    async with engine.connect() as c:
        assert await scalar(c, "SELECT count(*) FROM onboard.tenant") == 4


async def test_a_database_already_at_0002_upgrades_without_losing_data(engine: AsyncEngine) -> None:
    """The path every existing deployment takes: customers exist, 0003 is new."""
    await wipe_database()
    alembic("upgrade", "0002")
    async with engine.begin() as c:
        await c.execute(
            text(
                "INSERT INTO customers (customer_code, archetype, legal_name, tax_id) "
                "VALUES ('cust-keep', 'other', 'Keep Me', '12-3456789')"
            )
        )
    alembic("upgrade", "head")
    async with engine.connect() as c:
        assert (
            await scalar(c, "SELECT legal_name FROM customers WHERE customer_code = 'cust-keep'")
            == "Keep Me"
        )
        assert await scalar(c, "SELECT version_num FROM alembic_version") == HEAD
        assert await scalar(c, "SELECT count(*) FROM onboard.tenant") == 4
    async with engine.begin() as c:
        await c.execute(text("DELETE FROM customers WHERE customer_code = 'cust-keep'"))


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


async def test_downgrading_0004_refuses_while_users_are_invited(engine: AsyncEngine) -> None:
    alembic("upgrade", "head")
    async with engine.begin() as c:
        await c.execute(
            text(
                'INSERT INTO onboard."user" (user_type, email, display_name, status) '
                "VALUES ('external', 'i@example.com', 'I', 'invited')"
            )
        )
        await link_tenant(
            c,
            str(await scalar(c, "SELECT uid FROM onboard.\"user\" WHERE email = 'i@example.com'")),
            "00000000-0000-0000-0000-000000000002",
        )
    try:
        result = subprocess.run(
            [sys.executable, "-m", "alembic", "-c", "alembic.ini", "downgrade", "0003"],
            cwd=MODULE_ROOT,
            env={
                **os.environ,
                "DATABASE_URL": sync_url(),
                "ENVIRONMENT": "dev",
                "PWLOGIN_SEED": "off",
            },
            capture_output=True,
            text=True,
        )
        assert result.returncode != 0
        assert "Cannot downgrade 0004" in result.stdout + result.stderr
        async with engine.connect() as c:  # nothing was deleted, and the schema is still at head
            assert await scalar(c, "SELECT version_num FROM alembic_version") == HEAD
            assert (
                await scalar(
                    c, f"SELECT count(*) FROM onboard.\"user\" WHERE uid <> '{SYSTEM_USER}'"
                )
                == 1
            )
    finally:
        async with engine.begin() as c:
            await c.execute(text(DELETE_OTHER_USERS))


async def test_0007_moves_recorded_idp_ids_to_okta_user_id_and_drops_the_columns(
    engine: AsyncEngine,
) -> None:
    """Ids kept only on the user row are copied; ambiguous or already-taken ones are skipped."""
    await wipe_database()
    alembic("upgrade", "0006")
    async with engine.begin() as c:
        for email, issuer, idp_id, okta_id in [
            ("moves@example.com", "https://a.example", "00uMOVE", None),
            ("keeps@example.com", "https://a.example", "00uOLD", "00uKEPT"),
            ("dup1@example.com", "https://a.example", "00uDUP", None),
            ("dup2@example.com", "https://b.example", "00uDUP", None),
            ("none@example.com", None, None, None),
        ]:
            uid = await scalar(
                c,
                'INSERT INTO onboard."user" (user_type, email, display_name, '
                "idp_issuer, idp_user_id) VALUES ('external', :e, 'X', :i, :u) RETURNING uid",
                e=email,
                i=issuer,
                u=idp_id,
            )
            await c.execute(
                text(
                    "INSERT INTO onboard.user_addon_info (user_uid, okta_login, okta_user_id) "
                    "VALUES (:u, :e, :o)"
                ),
                {"u": uid, "e": email, "o": okta_id},
            )
    alembic("upgrade", "head")
    async with engine.connect() as c:
        rows: dict[str, str | None] = dict(
            (
                await c.execute(
                    text(
                        'SELECT u.email, a.okta_user_id FROM onboard."user" u '
                        "JOIN onboard.user_addon_info a ON a.user_uid = u.uid"
                    )
                )
            ).all()
        )
        assert rows == {
            "moves@example.com": "00uMOVE",
            "keeps@example.com": "00uKEPT",
            "dup1@example.com": None,
            "dup2@example.com": None,
            "none@example.com": None,
        }
        gone = await scalar(
            c,
            "SELECT count(*) FROM information_schema.columns WHERE table_schema = 'onboard' "
            "AND table_name = 'user' AND column_name IN ('idp_issuer', 'idp_user_id')",
        )
        assert gone == 0
    async with engine.begin() as c:
        await c.execute(text(DELETE_OTHER_USERS))


async def _user_at_0004(engine: AsyncEngine, email: str, tenant_uid: str) -> str:
    """A user the way 0004 stored it: the tenant is a column on the user."""
    async with engine.begin() as c:
        return str(
            await scalar(
                c,
                'INSERT INTO onboard."user" (user_type, tenant_uid, email, display_name) '
                "VALUES ('internal', :t, :e, 'U') RETURNING uid",
                t=tenant_uid,
                e=email,
            )
        )


def _alembic_result(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-m", "alembic", "-c", "alembic.ini", *args],
        cwd=MODULE_ROOT,
        env={**os.environ, "DATABASE_URL": sync_url(), "ENVIRONMENT": "dev", "PWLOGIN_SEED": "off"},
        capture_output=True,
        text=True,
    )


async def test_0005_gives_every_existing_user_a_membership_and_drops_the_column(
    engine: AsyncEngine,
) -> None:
    internal = OLD_ROOT_TENANT  # McKesson before MTIS_0001
    await wipe_database()
    alembic("upgrade", "0004")
    one = await _user_at_0004(engine, "one@example.com", internal)
    two = await _user_at_0004(engine, "two@example.com", internal)
    alembic("upgrade", "head")
    async with engine.connect() as c:
        rows = (
            await c.execute(
                text(
                    "SELECT user_uid::text, tenant_uid::text FROM onboard.user_tenant "
                    f"WHERE user_uid <> '{SYSTEM_USER}'"
                )
            )
        ).all()
        # McKesson moved to its new uid (MTIS_0001) and the staff also joined Provider Solutions.
        assert sorted(rows) == sorted(
            [(u, t) for u in (one, two) for t in (ROOT_TENANT, PS_TENANT)]
        )
        assert (
            await scalar(
                c,
                "SELECT count(*) FROM information_schema.columns "
                "WHERE table_schema = 'onboard' AND table_name = 'user' AND column_name = 'tenant_uid'",
            )
            == 0
        )
    async with engine.begin() as c:
        await c.execute(text(DELETE_OTHER_USERS))


async def test_downgrading_0005_puts_the_tenant_back_on_the_user(engine: AsyncEngine) -> None:
    internal = OLD_ROOT_TENANT  # McKesson before MTIS_0001
    await wipe_database()
    alembic("upgrade", "0004")
    uid = await _user_at_0004(engine, "back@example.com", internal)
    alembic("upgrade", "head")
    alembic("downgrade", "0004")
    async with engine.connect() as c:
        assert (
            await scalar(c, 'SELECT tenant_uid::text FROM onboard."user" WHERE uid = :u', u=uid)
            == internal
        )
        assert await scalar(c, "SELECT to_regclass('onboard.user_tenant') IS NULL") is True
        assert await scalar(c, "SELECT version_num FROM alembic_version") == "0004"
    alembic("upgrade", "head")  # and forward again: the round trip loses nothing
    async with engine.connect() as c:
        assert (
            await scalar(
                c, f"SELECT count(*) FROM onboard.user_tenant WHERE user_uid <> '{SYSTEM_USER}'"
            )
            == 2  # McKesson and Provider Solutions
        )
    async with engine.begin() as c:
        await c.execute(text(DELETE_OTHER_USERS))


async def test_downgrading_0005_refuses_when_a_user_has_no_tenant_or_several(
    engine: AsyncEngine,
) -> None:
    internal = ROOT_TENANT  # the database is at head here: McKesson has its new uid
    unassigned = "00000000-0000-0000-0000-000000000002"
    await wipe_database()
    alembic("upgrade", "head")
    async with engine.begin() as c:
        await c.execute(
            text(
                'INSERT INTO onboard."user" (user_type, email, display_name) '
                "VALUES ('internal', 'none@example.com', 'N')"
            )
        )
    try:
        for case in ("no tenant", "two tenants"):
            if case == "two tenants":
                async with engine.begin() as c:
                    uid = await scalar(
                        c, "SELECT uid FROM onboard.\"user\" WHERE email = 'none@example.com'"
                    )
                    await link_tenant(c, str(uid), internal)
                    await c.execute(
                        text(
                            'INSERT INTO onboard."user" (user_type, email, display_name) '
                            "VALUES ('external', 'multi@example.com', 'M')"
                        )
                    )
                    multi = await scalar(
                        c, "SELECT uid FROM onboard.\"user\" WHERE email = 'multi@example.com'"
                    )
                    await c.execute(
                        text(
                            "INSERT INTO onboard.tenant (tenant_code, tenant_type, name) "
                            "VALUES ('MULTI', 'external', 'Multi')"
                        )
                    )
                    other = await scalar(
                        c, "SELECT uid FROM onboard.tenant WHERE tenant_code = 'MULTI'"
                    )
                    await link_tenant(c, str(multi), unassigned)
                    await link_tenant(c, str(multi), str(other))
            result = _alembic_result("downgrade", "0004")
            assert result.returncode != 0, case
            assert "Cannot downgrade 0005" in result.stdout + result.stderr, case
            async with engine.connect() as c:  # nothing changed (the run is one transaction)
                assert await scalar(c, "SELECT version_num FROM alembic_version") == HEAD
    finally:
        async with engine.begin() as c:
            await c.execute(text(DELETE_OTHER_USERS))
            await c.execute(text("DELETE FROM onboard.tenant WHERE tenant_code = 'MULTI'"))


async def test_a_database_that_applied_the_okta_and_idp_changes_under_their_old_numbers_upgrades(
    engine: AsyncEngine,
) -> None:
    """One developer database ran these two changes as 0005 and 0006, before 0005_user_tenant landed:
    it has okta_user_id and no idp columns, but still user.tenant_uid and no user_tenant. After
    ``alembic stamp 0004`` the whole chain must run on it, keeping the Okta id."""
    unassigned = "00000000-0000-0000-0000-000000000002"
    await wipe_database()
    alembic("upgrade", "0004")
    async with engine.begin() as c:
        for statement in (
            "ALTER TABLE onboard.user_addon_info ADD COLUMN okta_user_id text",
            "CREATE UNIQUE INDEX user_addon_info_okta_user_id_idx ON onboard.user_addon_info "
            "(okta_user_id) WHERE okta_user_id IS NOT NULL",
            'ALTER TABLE onboard."user" DROP CONSTRAINT user_idp_pair_ck',
            'ALTER TABLE onboard."user" DROP CONSTRAINT user_idp_uk',
            'ALTER TABLE onboard."user" DROP COLUMN idp_user_id',
            'ALTER TABLE onboard."user" DROP COLUMN idp_issuer',
        ):
            await c.execute(text(statement))
        uid = await scalar(
            c,
            'INSERT INTO onboard."user" (user_type, tenant_uid, email, display_name, status) '
            "VALUES ('external', :t, 'kept@example.com', 'K', 'invited') RETURNING uid",
            t=unassigned,
        )
        await c.execute(
            text(
                "INSERT INTO onboard.user_addon_info (user_uid, okta_login, okta_user_id) "
                "VALUES (:u, 'kept@example.com', '00uKEPT')"
            ),
            {"u": uid},
        )
    alembic("upgrade", "head")
    async with engine.connect() as c:
        assert await scalar(c, "SELECT version_num FROM alembic_version") == HEAD
        assert (
            await scalar(
                c, "SELECT tenant_uid::text FROM onboard.user_tenant WHERE user_uid = :u", u=uid
            )
            == unassigned
        )
        assert (
            await scalar(
                c, "SELECT okta_user_id FROM onboard.user_addon_info WHERE user_uid = :u", u=uid
            )
            == "00uKEPT"
        )
        assert (
            await scalar(
                c,
                "SELECT count(*) FROM information_schema.columns WHERE table_schema = 'onboard' "
                "AND table_name = 'user' AND column_name IN ('tenant_uid', 'idp_issuer', 'idp_user_id')",
            )
            == 0
        )
    async with engine.begin() as c:
        await c.execute(text(DELETE_OTHER_USERS))
