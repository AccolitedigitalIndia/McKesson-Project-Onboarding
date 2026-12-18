"""Shared test types and helpers."""

from __future__ import annotations

import io
import json
from collections.abc import Callable
from typing import Any

from app.config import Settings

SettingsFactory = Callable[..., Settings]


def flatten_log_line(entry: dict[str, Any]) -> dict[str, Any]:
    """A log line of the log contract as one flat dict: ``attributes`` and ``attributes.http`` are
    merged into the envelope, the envelope winning. The tests read the fields the code logged, not
    where the contract writes them."""
    attributes = dict(entry.get("attributes") or {})
    http = attributes.pop("http", None)
    flat = {**attributes, **(http if isinstance(http, dict) else {})}
    flat.update({k: v for k, v in entry.items() if k != "attributes"})
    return flat


def parse_log_lines(buffer: io.StringIO) -> list[dict[str, Any]]:
    """The JSON log lines written to ``buffer``, each flattened (see ``flatten_log_line``)."""
    return [
        flatten_log_line(json.loads(x)) for x in buffer.getvalue().splitlines() if x.startswith("{")
    ]
