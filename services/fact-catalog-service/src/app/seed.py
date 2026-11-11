"""Load `data/facts.yaml` into PostgreSQL.

    poetry run alembic upgrade head
    poetry run python -m app.seed [--file PATH]     # run from the service directory

Reads DATABASE_URL from the environment or `.env`. Like migrations, this is a
release step (compose `seed` service, `docker run <image> python -m app.seed`),
never run at app startup.

Rules the loader follows:
- The YAML is validated completely **before** the database is touched.
- Idempotent: running it twice changes nothing the second time (`updated_at`
  does not move, because unchanged rows are not written).
- It only manages rows with `source = 'seed'`. A fact added through
  `POST /facts` (`source = 'admin'`) is never overwritten or deleted; if the YAML
  later defines the same name, the loader stops with an error instead.
- A seed fact that disappeared from the YAML is reported as an orphan and kept
  (rules may still reference it); remove it deliberately if it is really gone.
- A Postgres advisory lock serializes concurrent runs.

Exit codes: 0 ok, 1 invalid file or conflict, 2 configuration error.
"""

from __future__ import annotations

import argparse
import asyncio
import sys
import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml
from pydantic import ValidationError
from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import Settings
from app.db.engine import create_engine, create_sessionmaker
from app.db.models import Fact, FactRelationship, FactSource
from app.schemas.fact import FactDefinition

DEFAULT_FILE = Path(__file__).resolve().parent / "data" / "facts.yaml"

# Arbitrary constant: every fact-catalog seed run serializes on this key.
SEED_LOCK_KEY = 7_201_903_231


class SeedError(Exception):
    """The seed file is invalid, or it conflicts with data the loader must not touch."""


@dataclass(frozen=True)
class SeedResult:
    inserted: int
    updated: int
    unchanged: int
    links_added: int
    links_removed: int
    orphaned: tuple[str, ...]

    @property
    def changed(self) -> bool:
        return bool(self.inserted or self.updated or self.links_added or self.links_removed)


def load_definitions(path: Path) -> list[FactDefinition]:
    """Parse and fully validate the YAML file. Raises SeedError listing every problem."""
    try:
        raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    except (OSError, yaml.YAMLError) as exc:
        raise SeedError(f"cannot read {path}: {exc}") from exc
    if not isinstance(raw, dict) or not isinstance(raw.get("facts"), list):
        raise SeedError(f"{path}: expected a top-level 'facts:' list")

    problems: list[str] = []
    definitions: list[FactDefinition] = []
    for index, entry in enumerate(raw["facts"]):
        label = entry.get("name", f"#{index}") if isinstance(entry, dict) else f"#{index}"
        try:
            definitions.append(FactDefinition.model_validate(entry))
        except ValidationError as exc:
            for err in exc.errors():
                where = ".".join(str(part) for part in err["loc"])
                problems.append(f"{label}: {where or 'entry'}: {err['msg']}")

    seen: set[str] = set()
    for definition in definitions:
        if definition.name in seen:
            problems.append(f"{definition.name}: defined more than once")
        seen.add(definition.name)
    for definition in definitions:
        for link in definition.related:
            if link.name == definition.name:
                problems.append(f"{definition.name}: cannot be related to itself")
            elif link.name not in seen:
                problems.append(f"{definition.name}: related fact {link.name!r} is not defined")

    # Labels and aliases are how a rule's prose and example-table columns are matched
    # to facts, so two entries must never answer to the same term (ignoring case).
    label_owner: dict[str, str] = {}
    for definition in definitions:
        key = definition.label.lower()
        if key in label_owner:
            problems.append(
                f"{definition.name}: label {definition.label!r} is already the label of "
                f"{label_owner[key]!r}"
            )
        label_owner.setdefault(key, definition.name)
    alias_owner: dict[str, str] = {}
    for definition in definitions:
        for alias in definition.aliases:
            key = alias.lower()
            if label_owner.get(key, definition.name) != definition.name:
                problems.append(
                    f"{definition.name}: alias {alias!r} is the label of {label_owner[key]!r}"
                )
            elif alias_owner.get(key, definition.name) != definition.name:
                problems.append(
                    f"{definition.name}: alias {alias!r} is also an alias of {alias_owner[key]!r}"
                )
            alias_owner.setdefault(key, definition.name)

    if problems:
        raise SeedError("invalid fact definitions:\n  - " + "\n  - ".join(problems))
    return definitions


def _values(definition: FactDefinition) -> dict[str, Any]:
    """The columns a definition controls (everything except name, source and links)."""
    return {
        "label": definition.label,
        "aliases": definition.aliases,
        "kind": definition.kind.value,
        "type": definition.type.value,
        "category": definition.category,
        "description": definition.description,
        "example": definition.example,
        "allowed_values": definition.allowed_values,
        "collected_at_intake": definition.collected_at_intake,
        "downstream_systems": definition.downstream_systems,
    }


def _apply(row: Fact, definition: FactDefinition) -> bool:
    """Copy the definition onto the row. Returns True if anything actually changed."""
    changed = False
    for field, value in _values(definition).items():
        if getattr(row, field) != value:
            setattr(row, field, value)
            changed = True
    return changed


async def seed(session: AsyncSession, definitions: Sequence[FactDefinition]) -> SeedResult:
    """Upsert the definitions inside the caller's transaction."""
    await session.execute(text("SELECT pg_advisory_xact_lock(:key)"), {"key": SEED_LOCK_KEY})
    existing: dict[str, Fact] = {f.name: f for f in (await session.scalars(select(Fact))).all()}

    for definition in definitions:
        row = existing.get(definition.name)
        if row is not None and row.source != FactSource.SEED.value:
            raise SeedError(
                f"{definition.name!r} already exists with source {row.source!r}; "
                "the seed loader never overwrites it. Rename the YAML entry or remove the fact."
            )

    # A label already used by a fact this file does not define (an admin fact, or an
    # orphaned seed fact) would break the unique label index; say so clearly.
    defined = {definition.name for definition in definitions}
    label_outside = {f.label.lower(): f for name, f in existing.items() if name not in defined}
    for definition in definitions:
        other = label_outside.get(definition.label.lower())
        if other is not None:
            raise SeedError(
                f"label {definition.label!r} of {definition.name!r} is already used by "
                f"{other.name!r} (source {other.source!r}); labels must be unique ignoring case."
            )

    inserted = updated = unchanged = 0
    changed_names: set[str] = set()
    for definition in definitions:
        row = existing.get(definition.name)
        if row is None:
            row = Fact(name=definition.name, source=FactSource.SEED.value, **_values(definition))
            session.add(row)
            existing[definition.name] = row
            inserted += 1
            changed_names.add(definition.name)
        elif _apply(row, definition):
            updated += 1
            changed_names.add(definition.name)
    await session.flush()  # assigns ids to new rows

    # Links: make each seed fact's outgoing links match the YAML exactly.
    ids: dict[str, uuid.UUID] = {name: fact.id for name, fact in existing.items()}
    names_by_id = {fact_id: name for name, fact_id in ids.items()}
    seed_ids = [existing[definition.name].id for definition in definitions]
    current: dict[tuple[uuid.UUID, uuid.UUID, str], FactRelationship] = {
        (link.fact_id, link.related_fact_id, link.relationship_type): link
        for link in (
            await session.scalars(
                select(FactRelationship).where(FactRelationship.fact_id.in_(seed_ids))
            )
        ).all()
    }
    desired = {
        (ids[definition.name], ids[link.name], link.relationship_type.value)
        for definition in definitions
        for link in definition.related
    }
    links_added = links_removed = 0
    for key, link in current.items():
        if key not in desired:
            await session.delete(link)
            links_removed += 1
            changed_names.add(names_by_id[key[0]])
    for fact_id, related_id, relationship_type in sorted(desired - current.keys(), key=str):
        session.add(
            FactRelationship(
                fact_id=fact_id, related_fact_id=related_id, relationship_type=relationship_type
            )
        )
        links_added += 1
        changed_names.add(names_by_id[fact_id])
    await session.flush()

    unchanged = len(definitions) - len(changed_names)
    orphaned = tuple(
        sorted(
            name
            for name, fact in existing.items()
            if fact.source == FactSource.SEED.value and name not in defined
        )
    )
    return SeedResult(inserted, updated, unchanged, links_added, links_removed, orphaned)


async def _run(path: Path) -> int:
    try:
        settings = Settings()  # DATABASE_URL from the environment or .env
    except ValidationError:
        print("DATABASE_URL is not set (environment or .env).", file=sys.stderr)
        return 2
    try:
        definitions = load_definitions(path)  # validate before touching the database
    except SeedError as exc:
        print(exc, file=sys.stderr)
        return 1

    engine = create_engine(settings)
    try:
        async with create_sessionmaker(engine)() as session, session.begin():
            result = await seed(session, definitions)
    except SeedError as exc:
        print(exc, file=sys.stderr)
        return 1
    except IntegrityError as exc:
        # The pre-checks above catch the usual causes; this is the safety net (for
        # example two seed facts swapping labels in one run). The transaction rolled back.
        print(f"the database rejected the load, nothing was changed: {exc.orig}", file=sys.stderr)
        return 1
    finally:
        await engine.dispose()

    print(
        f"Seeded {len(definitions)} facts from {path.name}: {result.inserted} inserted, "
        f"{result.updated} updated, {result.unchanged} unchanged; "
        f"links +{result.links_added} -{result.links_removed}."
    )
    if result.orphaned:
        print(
            "WARNING: seed facts no longer in the file (kept, not deleted): "
            + ", ".join(result.orphaned),
            file=sys.stderr,
        )
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m app.seed", description=__doc__.split("\n")[0])
    parser.add_argument("--file", type=Path, default=DEFAULT_FILE, help="facts YAML to load")
    args = parser.parse_args(argv)
    return asyncio.run(_run(args.file))


if __name__ == "__main__":
    sys.exit(main())
