"""The models and the migrated database describe the same schema.

``alembic check`` compares tables, columns, types, defaults, indexes, unique and foreign keys. It
does not see check constraints, so those are covered here by name and by the values they allow.
"""

from __future__ import annotations

import re
from enum import StrEnum

import pytest
from mckesson_db import models  # noqa: F401  (registers every table on Base.metadata)
from mckesson_db.base import Base
from mckesson_db.constants import SCHEMA, SyncState, TenantStatus, TenantType, UserStatus, UserType
from sqlalchemy import text
from sqlalchemy.engine import Connection
from sqlalchemy.ext.asyncio import AsyncConnection

from tests.helpers import TABLES, alembic, column, scalar


def test_alembic_check_finds_no_difference_between_models_and_migrations(
    migrated_database: None,
) -> None:
    """Fails when a model is edited without a migration, or a migration without the model."""
    assert "No new upgrade operations detected" in alembic("check")


def test_the_test_helpers_list_every_model_table() -> None:
    assert sorted(TABLES) == sorted(t.name for t in Base.metadata.tables.values())


async def test_constraint_names_match(conn: AsyncConnection) -> None:
    in_database = set(
        await column(
            conn,
            "SELECT c.conname FROM pg_constraint c JOIN pg_namespace n ON n.oid = c.connamespace "
            "WHERE n.nspname = 'onboard' AND c.contype IN ('p', 'u', 'f', 'c')",
        )
    )
    in_models = {c.name for t in Base.metadata.tables.values() for c in t.constraints}
    assert in_database == in_models


async def test_index_names_match(conn: AsyncConnection) -> None:
    """Primary and unique keys are backed by indexes of the same name; what is left are the
    standalone indexes."""
    index_names = set(
        await column(conn, "SELECT indexname FROM pg_indexes WHERE schemaname = 'onboard'")
    )
    constraint_names = set(
        await column(
            conn,
            "SELECT c.conname FROM pg_constraint c JOIN pg_namespace n ON n.oid = c.connamespace "
            "WHERE n.nspname = 'onboard' AND c.contype IN ('p', 'u')",
        )
    )
    in_models = {i.name for t in Base.metadata.tables.values() for i in t.indexes}
    assert index_names - constraint_names == in_models


@pytest.mark.parametrize(
    ("constraint", "values"),
    [
        ("tenant_type_ck", TenantType),
        ("tenant_status_ck", TenantStatus),
        ("user_type_ck", UserType),
        ("user_status_ck", UserStatus),
        ("user_addon_info_sync_ck", SyncState),
    ],
)
async def test_check_constraints_allow_exactly_the_enum_values(
    conn: AsyncConnection, constraint: str, values: type[StrEnum]
) -> None:
    definition = await scalar(
        conn,
        "SELECT pg_get_constraintdef(c.oid) FROM pg_constraint c "
        "WHERE c.conname = :n AND c.connamespace = 'onboard'::regnamespace",
        n=constraint,
    )
    assert set(re.findall(r"'([^']*)'", str(definition))) == {v.value for v in values}


async def test_every_constraint_and_index_definition_matches_the_migrations(
    conn: AsyncConnection,
) -> None:
    """Builds the models' version of the schema next to the migrated one (same transaction, rolled
    back afterwards) and compares how PostgreSQL itself normalises each definition. Unlike
    ``alembic check`` this covers the BODY of every check constraint, plus unique and foreign keys
    (including ON DELETE) and indexes, so a typo in a model's CHECK text cannot pass."""

    def build_from_models(sync_conn: Connection) -> None:
        sync_conn.execute(text("CREATE SCHEMA onboard_models"))
        sync_conn.execution_options(schema_translate_map={SCHEMA: "onboard_models"})
        try:
            Base.metadata.create_all(sync_conn)
        finally:
            sync_conn.execution_options(schema_translate_map=None)

    await conn.run_sync(build_from_models)

    async def definitions(schema: str) -> dict[tuple[str, str, str], str]:
        found: dict[tuple[str, str, str], str] = {}
        constraints = await conn.execute(
            text(
                "SELECT t.relname, c.conname, pg_get_constraintdef(c.oid) FROM pg_constraint c "
                "JOIN pg_class t ON t.oid = c.conrelid "
                "JOIN pg_namespace n ON n.oid = c.connamespace "
                "WHERE n.nspname = :s AND c.contype IN ('p', 'u', 'f', 'c')"
            ),
            {"s": schema},
        )
        for table, name, definition in constraints:
            found[("constraint", table, name)] = definition.replace("onboard_models.", "onboard.")
        indexes = await conn.execute(
            text("SELECT tablename, indexname, indexdef FROM pg_indexes WHERE schemaname = :s"),
            {"s": schema},
        )
        for table, name, definition in indexes:
            found[("index", table, name)] = definition.replace("onboard_models.", "onboard.")
        return found

    migrated, from_models = await definitions("onboard"), await definitions("onboard_models")
    assert migrated.keys() == from_models.keys()
    differences = {
        k: (migrated[k], from_models[k]) for k in migrated if migrated[k] != from_models[k]
    }
    assert not differences, ("\n").join(
        f"{kind} {table}.{name}\n  migration: {a}\n  model:     {b}"
        for (kind, table, name), (a, b) in differences.items()
    )
