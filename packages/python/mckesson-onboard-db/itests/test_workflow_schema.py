# ruff: noqa: E501
"""The workflow-engine schema (migration WFE_0001): the ``config`` and ``runtime`` schemas.

``workflow_schema_checks.sql`` holds one check per rule the schema enforces: a statement that must
succeed (``t.ok``) or must be rejected (``t.bad``), for example "an approved workflow version cannot
change" or "two accounts of one onboarding can each have a current decision". The script runs here
statement by statement, in one transaction that is rolled back, and each check is its own test.
"""

from __future__ import annotations

import asyncio
import re
from enum import StrEnum
from pathlib import Path
from typing import Any

import pytest
from mckesson_db.workflow_constants import ENUM_COLUMNS
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine, create_async_engine
from testing.helpers import alembic, async_url, scalar, script_head, wipe_database

SCRIPT = Path(__file__).with_name("workflow_schema_checks.sql")
LABELS = re.findall(r"t\.(?:ok|bad)\('([A-Z]\d+[a-z]? [^']+)'", SCRIPT.read_text(encoding="utf-8"))


def statements(script: str) -> list[str]:
    """Split the script at semicolons that are not inside a $$ block (function bodies, check text)."""
    text = "\n".join(line for line in script.splitlines() if not line.lstrip().startswith("--"))
    out: list[str] = []
    start = 0
    inside = False
    i = 0
    while i < len(text):
        if text.startswith("$$", i):
            inside = not inside
            i += 2
            continue
        if text[i] == ";" and not inside:
            if text[start:i].strip():
                out.append(text[start:i].strip())
            start = i + 1
        i += 1
    if text[start:].strip():
        out.append(text[start:].strip())
    return out


async def _run_script() -> dict[str, tuple[bool, str]]:
    engine = create_async_engine(async_url())
    try:
        async with engine.connect() as conn:
            trans = await conn.begin()
            for statement in statements(SCRIPT.read_text(encoding="utf-8")):
                await conn.exec_driver_sql(statement)
            rows = await conn.exec_driver_sql("SELECT label, ok, detail FROM t.results")
            found: list[Any] = list(rows)
            results = {str(r[0]): (bool(r[1]), str(r[2])) for r in found}
            await trans.rollback()
            return results
    finally:
        await engine.dispose()


@pytest.fixture(scope="module")
def check_results(migrated_database: None) -> dict[str, tuple[bool, str]]:
    return asyncio.run(_run_script())


def test_the_script_has_the_checks_it_should() -> None:
    assert len(LABELS) == len(set(LABELS)), "a label is used twice"
    assert len(LABELS) >= 260


def test_every_check_the_script_ran_is_a_test(check_results: dict[str, tuple[bool, str]]) -> None:
    """A check whose label does not match the pattern above would run but never be asserted."""
    assert set(check_results) == set(LABELS)


@pytest.mark.parametrize("label", LABELS)
def test_check(check_results: dict[str, tuple[bool, str]], label: str) -> None:
    ok, detail = check_results[label]
    assert ok, detail


async def test_both_schemas_have_the_designed_tables(engine: AsyncEngine) -> None:
    async with engine.connect() as c:
        counts = {
            schema: await scalar(
                c,
                "SELECT count(*) FROM information_schema.tables WHERE table_schema = :s AND table_type = 'BASE TABLE'",
                s=schema,
            )
            for schema in ("config", "runtime")
        }
        # dev's 42 config tables + document_type_version, wizard_step and wizard_step_field (MK203_0001),
        # + onboarding_settings (OSET_0001)
        assert counts == {"config": 46, "runtime": 18}
        # every table carries created_by and updated_by as NOT NULL uuid, except the append-only ones, which have no updated_by
        rows = await c.exec_driver_sql(
            "SELECT table_schema || '.' || table_name FROM information_schema.tables t WHERE table_schema IN ('config', 'runtime') AND table_type = 'BASE TABLE' "
            "AND NOT EXISTS (SELECT 1 FROM information_schema.columns c WHERE c.table_schema = t.table_schema AND c.table_name = t.table_name "
            "AND c.column_name = 'created_by' AND c.data_type = 'uuid' AND c.is_nullable = 'NO')"
        )
        assert [r[0] for r in rows] == []


async def test_btree_gist_is_not_installed_into_the_workflow_schemas(engine: AsyncEngine) -> None:
    async with engine.connect() as c:
        assert (
            await scalar(
                c,
                "SELECT nspname FROM pg_extension e JOIN pg_namespace n ON n.oid = e.extnamespace WHERE extname = 'btree_gist'",
            )
            == "public"
        )


async def test_downgrading_wfe_0001_removes_both_schemas_and_upgrading_brings_them_back(
    engine: AsyncEngine,
) -> None:
    await wipe_database()
    alembic("upgrade", "head")
    alembic("downgrade", "MPL971_0001")
    async with engine.connect() as c:
        assert (
            await scalar(
                c, "SELECT count(*) FROM pg_namespace WHERE nspname IN ('config', 'runtime')"
            )
            == 0
        )
        assert await scalar(c, "SELECT version_num FROM alembic_version") == "MPL971_0001"
        assert await scalar(c, "SELECT count(*) FROM onboard.tenant") == 4  # the rest is untouched
    alembic("upgrade", "head")
    async with engine.connect() as c:
        assert (
            await scalar(
                c, "SELECT count(*) FROM pg_namespace WHERE nspname IN ('config', 'runtime')"
            )
            == 2
        )
        assert await scalar(c, "SELECT version_num FROM alembic_version") == script_head()


@pytest.mark.parametrize(
    ("table", "column", "values", "constraint"),
    ENUM_COLUMNS,
    ids=[f"{table}.{column}" for table, column, _, _ in ENUM_COLUMNS],
)
async def test_each_enum_column_allows_exactly_the_python_enum_values(
    conn: AsyncConnection, table: str, column: str, values: type[StrEnum], constraint: str
) -> None:
    schema, name = table.split(".")
    definition = await scalar(
        conn,
        "SELECT pg_get_constraintdef(c.oid) FROM pg_constraint c "
        "WHERE c.conname = :n AND c.connamespace = CAST(:s AS regnamespace) "
        "AND c.conrelid = CAST(:t AS regclass)",
        n=constraint,
        s=schema,
        t=table,
    )
    assert set(re.findall(r"'([^']*)'", str(definition))) == {v.value for v in values}
    kind = await scalar(
        conn,
        "SELECT data_type FROM information_schema.columns "
        "WHERE table_schema = :s AND table_name = :t AND column_name = :c",
        s=schema,
        t=name,
        c=column,
    )
    assert kind == "text"


async def test_there_are_no_postgresql_enum_types(conn: AsyncConnection) -> None:
    """The enums are Python code; the database only has text and CHECK constraints."""
    assert (
        await scalar(
            conn,
            "SELECT count(*) FROM pg_type t JOIN pg_namespace n ON n.oid = t.typnamespace "
            "WHERE t.typtype = 'e' AND n.nspname IN ('config', 'runtime', 'onboard', 'public')",
        )
        == 0
    )


def test_every_python_enum_is_used_by_a_column() -> None:
    import inspect

    from mckesson_db import workflow_constants

    defined = {
        cls
        for _, cls in inspect.getmembers(workflow_constants, inspect.isclass)
        if issubclass(cls, StrEnum) and cls is not StrEnum
    }
    assert defined == {values for _, _, values, _ in ENUM_COLUMNS}


async def test_wfe_0002_adds_the_owning_tenant_and_the_downgrade_removes_it(
    engine: AsyncEngine,
) -> None:
    column = (
        "SELECT count(*) FROM information_schema.columns WHERE table_schema = 'runtime' "
        "AND table_name = 'onboarding_case' AND column_name = 'owning_tenant_uid'"
    )
    await wipe_database()
    alembic("upgrade", "head")
    async with engine.connect() as c:
        assert await scalar(c, column) == 1
        assert (
            await scalar(
                c,
                "SELECT is_nullable FROM information_schema.columns WHERE table_schema = 'runtime' "
                "AND table_name = 'onboarding_case' AND column_name = 'owning_tenant_uid'",
            )
            == "NO"
        )
    alembic("downgrade", "WFE_0001")
    async with engine.connect() as c:
        assert await scalar(c, column) == 0
        assert await scalar(c, "SELECT to_regclass('runtime.onboarding_case') IS NOT NULL") is True
    alembic("upgrade", "head")
    async with engine.connect() as c:
        assert await scalar(c, column) == 1


async def test_wfe_0003_adds_the_role_and_user_type_of_a_task_and_the_downgrade_removes_them(
    engine: AsyncEngine,
) -> None:
    columns = (
        "SELECT count(*) FROM information_schema.columns WHERE table_schema = 'runtime' "
        "AND table_name = 'task' AND column_name IN ('for_role', 'for_user_type')"
    )
    await wipe_database()
    alembic("upgrade", "head")
    async with engine.connect() as c:
        assert await scalar(c, columns) == 2
        definition = str(
            await scalar(
                c,
                "SELECT pg_get_constraintdef(oid) FROM pg_constraint "
                "WHERE conname = 'task_for_user_type_ck' AND conrelid = 'runtime.task'::regclass",
            )
        )
        assert set(re.findall(r"'([^']*)'", definition)) == {"internal", "external"}
        both = str(
            await scalar(
                c,
                "SELECT pg_get_constraintdef(oid) FROM pg_constraint "
                "WHERE conname = 'task_for_role_and_user_type_ck'",
            )
        )
        assert "for_role IS NULL" in both and "for_user_type IS NULL" in both
    alembic("downgrade", "WFE_0002")
    async with engine.connect() as c:
        assert await scalar(c, columns) == 0
        assert await scalar(c, "SELECT to_regclass('runtime.task') IS NOT NULL") is True
    alembic("upgrade", "head")
    async with engine.connect() as c:
        assert await scalar(c, columns) == 2
