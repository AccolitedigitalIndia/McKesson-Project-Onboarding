"""Small helpers for the services' log events (ADR-0005)."""

from __future__ import annotations

import time


def changed_fields(changes: dict[str, object]) -> list[str]:
    """Names (never values) of the fields a write touched, for a log field."""
    return sorted(changes)


class Stopwatch:
    """Started when created; ``ms`` is the time since, for a ``duration_ms`` log field."""

    def __init__(self) -> None:
        self._started = time.perf_counter()

    @property
    def ms(self) -> float:
        return round((time.perf_counter() - self._started) * 1000, 2)
