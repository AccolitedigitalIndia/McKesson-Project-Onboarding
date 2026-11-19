# ruff: noqa: E501
"""How the migrations get a database from one state to another."""

from __future__ import annotations

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from tests.helpers import (
    MODULE_ROOT,
    alembic,
    scalar,
    wipe_database,
)


async def test_downgrade_removes_the_schema_and_upgrade_restores_it(engine: AsyncEngine) -> None:
    alembic("downgrade", "0002")
    async with engine.connect() as c:
        assert await scalar(c, "SELECT count(*) FROM pg_namespace WHERE nspname = 'onboard'") == 0
    alembic("upgrade", "head")
    async with engine.connect() as c:
        assert await scalar(c, "SELECT count(*) FROM onboard.tenant") == 1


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
        assert await scalar(c, "SELECT version_num FROM alembic_version") == "0003"
        assert await scalar(c, "SELECT count(*) FROM onboard.tenant") == 1
    async with engine.begin() as c:
        await c.execute(text("DELETE FROM customers WHERE customer_code = 'cust-keep'"))


def test_there_is_exactly_one_head() -> None:
    """Two heads mean two branches of history, which must be merged before release."""
    from alembic.config import Config
    from alembic.script import ScriptDirectory

    config = Config(str(MODULE_ROOT / "alembic.ini"))
    config.set_main_option("script_location", str(MODULE_ROOT / "migrations"))
    assert ScriptDirectory.from_config(config).get_heads() == ["0003"]


async def test_upgrading_twice_changes_nothing(engine: AsyncEngine) -> None:
    alembic("upgrade", "head")
    alembic("upgrade", "head")
    async with engine.connect() as c:
        assert await scalar(c, "SELECT version_num FROM alembic_version") == "0003"
        assert await scalar(c, "SELECT count(*) FROM onboard.tenant") == 1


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
        assert await scalar(c, "SELECT version_num FROM alembic_version") == "0003"
