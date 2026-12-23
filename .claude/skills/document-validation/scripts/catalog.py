"""Read the machine-readable part of the catalog: its version, types and requirements.

The catalog is references/document-types.md. This module reads the "Catalog version" line and
the Requirements and Types tables, so the scripts and the playground follow the catalog instead
of holding a second copy of it.

Usage:
    python catalog.py            (prints the catalog as JSON)

Standard library only.
"""

from __future__ import annotations

import json
import re
import sys
from dataclasses import dataclass
from pathlib import Path

CATALOG_FILE = Path(__file__).resolve().parent.parent / "references" / "document-types.md"
TIME_MODELS = ("lifetime", "dated", "periodic", "annual", "forward", "expiring")

_VERSION_RE = re.compile(r"^\s*\**Catalog version:\**\s*`?([A-Za-z0-9._-]+)`?", re.M)
_SLUG = r"[a-z][a-z0-9_]*"
_TYPE_ROW_RE = re.compile(
    rf"^\| `({_SLUG})` \| `({'|'.join(TIME_MODELS)})` \| ([^|]*) \| `({_SLUG})` \|\s*$", re.M
)
_REQUIREMENT_ROW_RE = re.compile(rf"^\| `({_SLUG})` \| ((?:`{_SLUG}`(?: or | \+ )?)+) \|", re.M)


class CatalogError(ValueError):
    """The catalog file cannot be read or does not hold what the scripts need."""


@dataclass(frozen=True)
class Catalog:
    version: str
    # type -> {"time_model", "period", "requirement"}
    types: dict[str, dict[str, str]]
    # requirement -> alternatives; each alternative is the types that are needed together
    requirements: dict[str, list[list[str]]]

    def accepted_types(self, requirement: str) -> set[str]:
        return {name for alternative in self.requirements[requirement] for name in alternative}

    def to_json(self) -> dict[str, object]:
        return {"version": self.version, "types": self.types, "requirements": self.requirements}


def _section(text: str, heading: str) -> str:
    """The text under one '## heading', up to the next heading of that level."""
    match = re.search(rf"^## {re.escape(heading)}\s*$(.*?)(?=^## |\Z)", text, flags=re.M | re.S)
    return match.group(1) if match else ""


def load(catalog_file: Path = CATALOG_FILE) -> Catalog:
    try:
        text = catalog_file.read_text(encoding="utf-8")
    except OSError as exc:
        raise CatalogError(f"cannot read the catalog: {catalog_file.name}") from exc
    version = _VERSION_RE.search(text)
    if not version:
        raise CatalogError("the catalog has no 'Catalog version:' line")
    types = {
        name: {"time_model": model, "period": period.strip(), "requirement": requirement}
        for name, model, period, requirement in _TYPE_ROW_RE.findall(_section(text, "Types"))
    }
    requirements = {
        name: [re.findall(rf"`({_SLUG})`", part) for part in met_by.split(" or ")]
        for name, met_by in _REQUIREMENT_ROW_RE.findall(_section(text, "Requirements"))
    }
    if not types or not requirements:
        raise CatalogError("the catalog has no Types table or no Requirements table")
    for name, entry in types.items():
        requirement = entry["requirement"]
        if requirement not in requirements or name not in {
            item for alternative in requirements[requirement] for item in alternative
        }:
            raise CatalogError(f"type {name} is not listed under requirement {requirement}")
    for name, alternatives in requirements.items():
        for item in (item for alternative in alternatives for item in alternative):
            if item not in types:
                raise CatalogError(f"requirement {name} names an unknown type {item}")
    return Catalog(version.group(1), types, requirements)


def main(argv: list[str]) -> int:
    if argv:
        print(__doc__)
        return 2
    try:
        print(json.dumps(load().to_json(), indent=2))
    except CatalogError as exc:
        print(json.dumps({"error": str(exc)}))
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
