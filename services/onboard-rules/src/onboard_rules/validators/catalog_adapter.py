"""The rule API's data catalog (`domain/catalog.py`, YAML) as a `FactCatalog` for the validators."""

from __future__ import annotations

from ..domain.catalog import Catalog, ValueConversionError, convert_value


class CatalogAdapter:
    def __init__(self, catalog: Catalog) -> None:
        self._catalog = catalog

    def has_fact(self, name: str) -> bool:
        return name in self._catalog.facts

    def has_outcome(self, name: str) -> bool:
        return name in self._catalog.outcomes

    def label(self, name: str) -> str | None:
        entry = self._catalog.entry(name)
        return entry.label if entry else None

    def check_value(self, name: str, text: str) -> str | None:
        entry = self._catalog.entry(name)
        if entry is None:
            return None
        try:
            convert_value(entry, text)
        except ValueConversionError as exc:
            return str(exc)
        return None

    def collected(self, name: str) -> bool | None:
        entry = self._catalog.facts.get(name)
        return entry.collected if entry else None
