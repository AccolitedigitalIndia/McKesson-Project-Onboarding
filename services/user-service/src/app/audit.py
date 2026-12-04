from __future__ import annotations


def changed_fields(changes: dict[str, object]) -> str:
    """Names (never values) of the fields a write touched, for a log line."""
    return ",".join(sorted(changes))
