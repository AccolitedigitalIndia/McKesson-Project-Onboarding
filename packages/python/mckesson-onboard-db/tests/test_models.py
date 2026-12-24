"""The models as Python objects. No database: these check the rules the schema is held to."""

from __future__ import annotations

import re
import uuid
from pathlib import Path

import pytest
from mckesson_db import models
from mckesson_db.alembic_options import COMPARE_OPTIONS, include_name
from mckesson_db.base import Base
from mckesson_db.constants import INTERNAL_TENANT_UID, SCHEMA, TenantStatus, UserType
from sqlalchemy import CheckConstraint, Enum, ForeignKeyConstraint, Index, Integer, Text
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import configure_mappers
from sqlalchemy.sql.schema import Table

EXPECTED_TABLES = {
    "auth_group",
    "auth_group_permission",
    "auth_permission",
    "inactive_user_report_item",
    "job_run",
    "tenant",
    "user",
    "user_addon_info",
    "user_credential",
    "user_group",
    "user_okta_status_event",
    "user_session",
    "user_tenant",
}
STANDARD_COLUMNS = {"uid", "created_at", "updated_at", "created_by", "updated_by", "retention_days"}
VERSIONS = Path(__file__).resolve().parents[1] / "migrations" / "versions"


def tables() -> list[Table]:
    return list(Base.metadata.tables.values())


def table_of(model: type[Base]) -> Table:
    """The Table behind a model (``__table__`` is typed as the broader FromClause)."""
    return Base.metadata.tables[f"{SCHEMA}.{model.__tablename__}"]


def test_the_models_describe_exactly_the_seven_onboard_tables() -> None:
    assert {t.name for t in tables()} == EXPECTED_TABLES
    assert {t.schema for t in tables()} == {SCHEMA}
    assert {m.__tablename__ for m in (models.Tenant, models.User)} <= EXPECTED_TABLES


@pytest.mark.parametrize("table", tables(), ids=lambda t: t.name)
def test_every_table_has_the_standard_columns(table: Table) -> None:
    assert STANDARD_COLUMNS <= set(table.columns.keys())
    uid, created_at, updated_at = table.c.uid, table.c.created_at, table.c.updated_at
    assert [c.name for c in table.primary_key.columns] == ["uid"]
    assert isinstance(uid.type, UUID) and uid.server_default is not None
    assert not created_at.nullable and not updated_at.nullable
    assert created_at.type.timezone and updated_at.type.timezone  # type: ignore[attr-defined]
    assert isinstance(table.c.retention_days.type, Integer) and table.c.retention_days.nullable
    # created_by / updated_by are optional foreign keys to user.uid
    for name in ("created_by", "updated_by"):
        column = table.c[name]
        assert column.nullable
        (fk,) = column.foreign_keys
        assert fk.target_fullname == f"{SCHEMA}.user.uid"
        assert fk.constraint is not None and fk.constraint.name == f"{table.name}_{name}_fk"


@pytest.mark.parametrize("table", tables(), ids=lambda t: t.name)
def test_every_constraint_and_index_has_an_explicit_conventional_name(table: Table) -> None:
    suffixes = {
        "PrimaryKeyConstraint": "_pk",
        "UniqueConstraint": "_uk",
        "ForeignKeyConstraint": "_fk",
        "CheckConstraint": "_ck",
    }
    for constraint in table.constraints:
        name = str(constraint.name or "")
        assert name, f"{table.name}: unnamed {type(constraint).__name__}"
        assert name.startswith(f"{table.name}_"), name
        assert name.endswith(suffixes[type(constraint).__name__]), name
        assert len(name) <= 63, f"{name} is longer than PostgreSQL's 63-character limit"
    for index in table.indexes:
        assert (
            index.name and index.name.startswith(f"{table.name}_") and index.name.endswith("_idx")
        )


def test_names_are_unique_across_the_schema() -> None:
    names = [c.name for t in tables() for c in t.constraints] + [
        i.name for t in tables() for i in t.indexes
    ]
    assert len(names) == len(set(names))


def test_enumerations_are_text_with_checks_never_native_enums() -> None:
    for table in tables():
        assert not [c for c in table.columns if isinstance(c.type, Enum)], table.name
    for column in (table_of(models.Tenant).c.status, table_of(models.User).c.user_type):
        assert isinstance(column.type, Text)
    checks = {c.name for t in tables() for c in t.constraints if isinstance(c, CheckConstraint)}
    assert {"tenant_status_ck", "tenant_type_ck", "user_type_ck"} <= checks


def test_a_user_belongs_to_tenants_only_through_user_tenant() -> None:
    assert "tenant_uid" not in table_of(models.User).c
    link = table_of(models.UserTenant)
    foreign_keys = {
        c.name: ([col.name for col in c.columns], {e.target_fullname for e in c.elements})
        for c in link.constraints
        if isinstance(c, ForeignKeyConstraint)
        and c.name in {"user_tenant_user_fk", "user_tenant_tenant_fk"}
    }
    assert foreign_keys == {
        "user_tenant_user_fk": (["user_uid"], {f"{SCHEMA}.user.uid"}),
        "user_tenant_tenant_fk": (["tenant_uid"], {f"{SCHEMA}.tenant.uid"}),
    }
    assert "user_tenant_pair_uk" in {c.name for c in link.constraints}


def test_the_functional_email_index_is_declared() -> None:
    index = next(
        i
        for i in table_of(models.User).indexes
        if isinstance(i, Index) and i.name == "user_email_idx"
    )
    assert "lower(email)" in str(index.expressions[0])


def test_every_relationship_refuses_implicit_loading() -> None:
    """lazy="raise": an unloaded relationship is an error, not a hidden query or an async crash."""
    configure_mappers()
    for mapper in Base.registry.mappers:
        for relationship in mapper.relationships:
            assert relationship.lazy == "raise", f"{mapper.class_.__name__}.{relationship.key}"


def test_repr_never_exposes_personal_data_or_touches_the_database() -> None:
    uid = uuid.uuid4()
    user = models.User(uid=uid, email="amit.patel@example.com", display_name="Dr Amit Patel")
    text = repr(user)
    assert str(uid) in text
    assert "example.com" not in text and "Amit" not in text
    assert repr(models.User()) == "<User uid=None>"


def test_the_reserved_tenant_uid_matches_the_migration() -> None:
    """The migration keeps its own copy of the literal (it must not import application code)."""
    source = (VERSIONS.parent / "archive" / "MTIS_0001_internal_tenants.py").read_text(encoding="utf-8")
    match = re.search(r'(?m)^_ROOT = "([0-9a-f-]{36})"', source)
    assert match and uuid.UUID(match.group(1)) == INTERNAL_TENANT_UID


def test_migrations_are_frozen_snapshots_that_never_import_the_models() -> None:
    for path in VERSIONS.glob("*.py"):
        source = path.read_text(encoding="utf-8")
        assert "mckesson_db" not in source, f"{path.name} imports application code"


def test_enum_constants_have_the_values_the_schema_allows() -> None:
    assert {v.value for v in TenantStatus} == {"active", "disabled"}
    assert {v.value for v in UserType} == {"internal", "external"}


def test_alembic_only_compares_the_onboard_schema() -> None:
    assert include_name(SCHEMA, "schema", {}) is True
    assert (
        include_name(None, "schema", {}) is False
    )  # public: customers etc. belong to bff-customer
    assert include_name("other", "schema", {}) is False
    assert include_name("tenant", "table", {"schema_name": SCHEMA}) is True
    assert (
        COMPARE_OPTIONS["compare_type"] is True
        and COMPARE_OPTIONS["compare_server_default"] is True
    )
