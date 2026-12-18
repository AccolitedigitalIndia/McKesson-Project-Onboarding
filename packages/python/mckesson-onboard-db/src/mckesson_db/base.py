"""The declarative base, and the columns every table in the onboard schema carries.

Conventions (they match the raw DDL in migration 0003, which is the source of truth):

* Every table lives in the ``onboard`` schema and has the six standard columns below.
* Every constraint and index is named explicitly. The naming convention is only a safety net:
  a ``CheckConstraint`` must be given a short name (``"status"``), which becomes
  ``<table>_status_ck``; an unnamed primary key becomes ``<table>_pk``.
* Enumerations are ``text`` plus a ``CHECK`` constraint (see ``constants``), never a native
  PostgreSQL enum, so adding a value is a small migration and not a type change.
* The models describe the schema. Triggers, functions and the seed row are DDL and live only in
  the migrations; the tests check that the two agree.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from enum import StrEnum

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    FetchedValue,
    ForeignKey,
    Integer,
    MetaData,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import DeclarativeBase, Mapped, declared_attr, mapped_column

from mckesson_db.constants import SCHEMA

NAMING_CONVENTION = {
    "pk": "%(table_name)s_pk",
    "uq": "%(table_name)s_%(column_0_N_name)s_uk",
    "fk": "%(table_name)s_%(column_0_N_name)s_fk",
    "ix": "%(table_name)s_%(column_0_N_name)s_idx",
    "ck": "%(table_name)s_%(constraint_name)s_ck",
}


class Base(DeclarativeBase):
    metadata = MetaData(schema=SCHEMA, naming_convention=NAMING_CONVENTION)

    # Fetch server-generated values (uid, created_at, the trigger-maintained updated_at) in the
    # same statement that writes them (INSERT/UPDATE ... RETURNING). Without this an async
    # session would lazy-load them later, which fails outside a greenlet.
    __mapper_args__ = {"eager_defaults": True}

    def __repr__(self) -> str:
        # Reads the instance dict only: a repr must never trigger a query or expose a column
        # value (emails and names are personal data).
        return f"<{type(self).__name__} uid={self.__dict__.get('uid')}>"


RUNTIME_SCHEMA = "runtime"


class RuntimeBase(DeclarativeBase):
    """Base for the workflow engine's ``runtime`` schema (migration WFE_0001).

    Kept apart from ``Base`` on purpose: ``Base.metadata`` is the ``onboard`` schema that the
    migrations and the model tests compare against. Same naming and eager fetch as ``Base``.
    """

    metadata = MetaData(schema=RUNTIME_SCHEMA, naming_convention=NAMING_CONVENTION)
    __mapper_args__ = {"eager_defaults": True}

    def __repr__(self) -> str:
        return f"<{type(self).__name__} uid={self.__dict__.get('uid')}>"


class StandardColumns:
    """The six columns every table has: uid, created_at, updated_at, created_by, updated_by,
    retention_days.

    ``created_by`` / ``updated_by`` are nullable: the seed tenant, first-login rows and system
    jobs have no acting user. The application sets them; the database only guarantees that a
    value refers to a real user. They are added with ``use_alter`` because ``tenant`` and
    ``user`` point at each other, exactly as migration 0003 adds them after the tables.

    ``retention_days`` is how long the row is kept; NULL means no limit. Use
    ``retention_days_check()`` in each table's ``__table_args__``.
    """

    uid: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()")
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    # Kept current by the onboard.set_updated_at trigger, hence server_onupdate.
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), server_onupdate=FetchedValue()
    )
    retention_days: Mapped[int | None] = mapped_column(Integer)

    @declared_attr
    def created_by(cls) -> Mapped[uuid.UUID | None]:
        return _audit_column(cls, "created_by")

    @declared_attr
    def updated_by(cls) -> Mapped[uuid.UUID | None]:
        return _audit_column(cls, "updated_by")


def _audit_column(cls: object, column: str) -> Mapped[uuid.UUID | None]:
    """An optional foreign key to user.uid, named ``<table>_<column>_fk``."""
    table = getattr(cls, "__tablename__")
    return mapped_column(
        UUID(as_uuid=True),
        ForeignKey(f"{SCHEMA}.user.uid", name=f"{table}_{column}_fk", use_alter=True),
    )


class RuntimeStandardColumns(StandardColumns):
    """The six standard columns for a ``runtime`` table (``RuntimeBase``).

    ``created_by`` / ``updated_by`` are NOT NULL in the runtime tables (every row has a real writer,
    the system user at least), and are plain uuid columns here with no ``ForeignKey``: the
    ``onboard.user`` table they refer to is in ``Base.metadata``, not ``RuntimeBase.metadata``, so a
    foreign key would make ``create_all``, flush ordering and model checks raise
    ``NoReferencedTableError``. The database still enforces it (the foreign keys are in the
    migrations, as the other runtime foreign keys are).
    """

    @declared_attr
    def created_by(cls) -> Mapped[uuid.UUID]:
        return mapped_column(UUID(as_uuid=True), nullable=False)

    @declared_attr
    def updated_by(cls) -> Mapped[uuid.UUID]:
        return mapped_column(UUID(as_uuid=True), nullable=False)


def retention_days_check() -> CheckConstraint:
    """``<table>_retention_days_ck``: a retention period, when set, is positive."""
    return CheckConstraint("retention_days IS NULL OR retention_days > 0", name="retention_days")


def one_of(column: str, values: type[StrEnum]) -> str:
    """SQL for ``column IN ('a', 'b')`` from an enumeration: the allowed values are written once."""
    return f"{column} IN ({', '.join(repr(v.value) for v in values)})"


__all__ = [
    "Base",
    "NAMING_CONVENTION",
    "RuntimeBase",
    "RuntimeStandardColumns",
    "StandardColumns",
    "one_of",
    "retention_days_check",
]
