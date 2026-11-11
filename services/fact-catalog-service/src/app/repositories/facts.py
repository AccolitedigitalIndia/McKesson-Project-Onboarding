"""Data access for the fact catalog. Routes never build queries themselves.

Repositories `flush()` (so constraint violations surface here and can be
translated into domain errors) but never `commit()` — the caller owns the
transaction boundary.

This repository is read-mostly: the only write is `create`, used by the
admin-only `POST /facts`, and it always records `source = 'admin'`.
"""

from __future__ import annotations

from collections.abc import Sequence

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.db.models import Fact, FactKind, FactRelationship, FactSource
from app.schemas.fact import FactCreate


class DuplicateFactError(Exception):
    """A fact with this name, or this label (ignoring case), already exists."""

    def __init__(self, field: str, value: str) -> None:
        super().__init__(f"a fact with {field} {value!r} already exists")
        self.field = field
        self.value = value


_UNIQUE_CONSTRAINTS = {"uq_facts_name": "name", "uq_facts_label_lower": "label"}


def _violated_unique_field(exc: IntegrityError) -> str | None:
    """Which of our unique constraints an IntegrityError violated, as a field name."""
    # SQLAlchemy's asyncpg adapter keeps the driver exception as __cause__;
    # asyncpg exposes the violated constraint as a structured attribute.
    driver_exc = getattr(exc.orig, "__cause__", None)
    constraint = getattr(driver_exc, "constraint_name", None)
    if constraint is not None:
        return _UNIQUE_CONSTRAINTS.get(str(constraint))
    message = str(exc.orig)  # other drivers
    return next((field for name, field in _UNIQUE_CONSTRAINTS.items() if name in message), None)


class FactRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def list_facts(
        self, *, kind: FactKind | None = None, category: str | None = None
    ) -> Sequence[Fact]:
        stmt = select(Fact).order_by(Fact.category, Fact.name)
        if kind is not None:
            # A "both" entry is an input AND an output, so it matches either filter.
            kinds = [kind.value, FactKind.BOTH.value] if kind is not FactKind.BOTH else [kind.value]
            stmt = stmt.where(Fact.kind.in_(kinds))
        if category is not None:
            stmt = stmt.where(Fact.category == category)
        return (await self._session.scalars(stmt)).all()

    async def get_by_name(self, name: str) -> Fact | None:
        stmt = (
            select(Fact)
            .where(Fact.name == name)
            .options(selectinload(Fact.relationships).joinedload(FactRelationship.related_fact))
        )
        return (await self._session.scalars(stmt)).one_or_none()

    async def create(self, data: FactCreate) -> Fact:
        fact = Fact(
            name=data.name,
            label=data.label,
            aliases=data.aliases,
            kind=data.kind.value,
            type=data.type.value,
            category=data.category,
            description=data.description,
            example=data.example,
            allowed_values=data.allowed_values,
            collected_at_intake=data.collected_at_intake,
            downstream_systems=data.downstream_systems,
            source=FactSource.ADMIN.value,
        )
        self._session.add(fact)
        try:
            await self._session.flush()
        except IntegrityError as exc:
            field = _violated_unique_field(exc)
            if field is not None:
                raise DuplicateFactError(field, getattr(data, field)) from exc
            raise
        return fact
