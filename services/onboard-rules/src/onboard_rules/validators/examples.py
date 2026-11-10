"""Match example-table columns to facts and outcomes (by name or by catalog label)."""

from __future__ import annotations


def column_of(headers: list[str], name: str, label: str | None) -> int | None:
    """Index of the column that stands for `name`, or None. Matches the name, the name with
    spaces instead of underscores, or the catalog label, ignoring case."""
    wanted = {name.lower(), name.replace("_", " ").lower()}
    if label:
        wanted.add(label.lower())
    for i, header in enumerate(headers):
        if header.strip().lower() in wanted:
            return i
    return None
