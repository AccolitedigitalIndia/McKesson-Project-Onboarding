"""Data catalog: facts and outcomes a rule may use. Loaded from YAML; read-only for the agent."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Any

import yaml

CATALOG_DIR = Path(__file__).parent / "catalog"
TYPES = {"yes/no", "number", "money", "text", "date", "choice", "choices", "state"}

US_STATES = [
    "Alabama",
    "Alaska",
    "Arizona",
    "Arkansas",
    "California",
    "Colorado",
    "Connecticut",
    "Delaware",
    "District of Columbia",
    "Florida",
    "Georgia",
    "Hawaii",
    "Idaho",
    "Illinois",
    "Indiana",
    "Iowa",
    "Kansas",
    "Kentucky",
    "Louisiana",
    "Maine",
    "Maryland",
    "Massachusetts",
    "Michigan",
    "Minnesota",
    "Mississippi",
    "Missouri",
    "Montana",
    "Nebraska",
    "Nevada",
    "New Hampshire",
    "New Jersey",
    "New Mexico",
    "New York",
    "North Carolina",
    "North Dakota",
    "Ohio",
    "Oklahoma",
    "Oregon",
    "Pennsylvania",
    "Puerto Rico",
    "Rhode Island",
    "South Carolina",
    "South Dakota",
    "Tennessee",
    "Texas",
    "Utah",
    "Vermont",
    "Virginia",
    "Washington",
    "West Virginia",
    "Wisconsin",
    "Wyoming",
]  # 50 states + DC + Puerto Rico = 52


class CatalogError(ValueError):
    pass


class ValueConversionError(ValueError):
    pass


@dataclass(frozen=True)
class Entry:
    name: str
    label: str
    type: str
    aliases: tuple[str, ...] = ()
    values: tuple[str, ...] = ()
    description: str = ""
    collected: bool = True
    downstream: tuple[str, ...] = ()
    is_outcome: bool = False

    def terms(self) -> list[str]:
        return [self.label, *self.aliases]

    def mentioned_in(self, text: str) -> bool:
        """A statement mentions an entry when it contains the label or an alias, ignoring case."""
        low = text.lower()
        return any(t.lower() in low for t in self.terms())

    def allowed_values(self) -> tuple[str, ...]:
        return tuple(US_STATES) if self.type == "state" else self.values

    def to_dict(self) -> dict[str, Any]:
        d: dict[str, Any] = {"name": self.name, "label": self.label, "type": self.type}
        if self.aliases:
            d["aliases"] = list(self.aliases)
        if self.type in {"choice", "choices"}:
            d["allowed_values"] = list(self.values)
        if self.type == "state":
            d["allowed_values"] = "any US state, the District of Columbia or Puerto Rico"
        if self.description:
            d["description"] = self.description
        if not self.is_outcome:
            d["collected_at_intake"] = self.collected
            d["downstream_systems"] = list(self.downstream)
        return d


@dataclass
class Catalog:
    facts: dict[str, Entry] = field(default_factory=dict)
    outcomes: dict[str, Entry] = field(default_factory=dict)

    def entry(self, name: str) -> Entry | None:
        return self.facts.get(name) or self.outcomes.get(name)

    def by_label(self, label: str) -> Entry | None:
        low = label.strip().lower()
        for e in [*self.facts.values(), *self.outcomes.values()]:
            if e.label.lower() == low:
                return e
        return None

    def to_dict(self) -> dict[str, Any]:
        return {
            "facts": [e.to_dict() for e in self.facts.values()],
            "outcomes": [e.to_dict() for e in self.outcomes.values()],
        }


def _load_entries(path: Path, is_outcome: bool) -> list[Entry]:
    raw = yaml.safe_load(path.read_text(encoding="utf-8")) or []
    out = []
    for r in raw:
        try:
            e = Entry(
                name=r["name"],
                label=r["label"],
                type=r["type"],
                aliases=tuple(r.get("aliases", [])),
                values=tuple(r.get("values", [])),
                description=r.get("description", ""),
                collected=bool(r.get("collected", True)),
                downstream=tuple(r.get("downstream", [])),
                is_outcome=is_outcome,
            )
        except KeyError as exc:
            raise CatalogError(f"{path.name}: entry {r!r} is missing {exc}") from exc
        if e.type not in TYPES:
            raise CatalogError(f"{path.name}: {e.name} has unknown type {e.type!r}")
        if e.type in {"choice", "choices"} and not e.values:
            raise CatalogError(f"{path.name}: {e.name} is a {e.type} but lists no values")
        out.append(e)
    return out


def load_catalog(directory: Path | None = None) -> Catalog:
    d = directory or CATALOG_DIR
    cat = Catalog()
    seen_names: set[str] = set()
    seen_labels: set[str] = set()
    for fname, is_out in (("facts.yaml", False), ("outcomes.yaml", True)):
        for e in _load_entries(d / fname, is_out):
            if e.name in seen_names:
                raise CatalogError(f"Duplicate catalog name {e.name!r}")
            if e.label.lower() in seen_labels:
                raise CatalogError(f"Duplicate catalog label {e.label!r}")
            seen_names.add(e.name)
            seen_labels.add(e.label.lower())
            (cat.outcomes if is_out else cat.facts)[e.name] = e
    return cat


# ---------- value conversion ----------

_YES = {"yes", "true"}
_NO = {"no", "false"}


def convert_value(entry: Entry, text: str) -> Any:
    """Convert example text to the entry's type. Raises ValueConversionError."""
    t = text.strip()
    kind = entry.type
    if t == "":
        return None  # the example leaves this fact unset
    try:
        if kind == "yes/no":
            if t.lower() in _YES:
                return True
            if t.lower() in _NO:
                return False
            raise ValueError
        if kind == "number":
            return float(t.replace(",", "")) if "." in t else int(t.replace(",", ""))
        if kind == "money":
            m = re.fullmatch(r"\$?\s*([\d,]+(?:\.\d+)?)", t)
            if not m:
                raise ValueError
            n = m.group(1).replace(",", "")
            return float(n) if "." in n else int(n)
        if kind == "date":
            return date.fromisoformat(t)
        if kind in {"choice", "state"}:
            allowed = entry.allowed_values()
            for a in allowed:
                if a.lower() == t.lower():
                    return a
            raise ValueError
        if kind == "choices":
            items = [i.strip() for i in t.split(",") if i.strip()]
            allowed_map = {a.lower(): a for a in entry.values}
            bad = [i for i in items if i.lower() not in allowed_map]
            if bad:
                raise ValueConversionError(
                    f"'{', '.join(bad)}' is not one of the allowed values for {entry.label}"
                )
            return [allowed_map[i.lower()] for i in items]
        return t  # text
    except ValueConversionError:
        raise
    except ValueError:
        hint = ""
        if entry.allowed_values() and kind != "state":
            hint = f" (allowed: {', '.join(entry.allowed_values())})"
        elif kind == "date":
            hint = " (use a date such as 2026-12-01)"
        raise ValueConversionError(
            f"'{text}' is not a valid {kind} value for {entry.label}{hint}"
        ) from None
