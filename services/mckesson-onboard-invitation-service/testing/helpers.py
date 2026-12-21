"""Shared test types and helpers."""

from __future__ import annotations

import io
import json
from collections.abc import Callable
from typing import Any

from app.config import Settings
from mckesson_logging import ENVELOPE_FIELDS

SettingsFactory = Callable[..., Settings]


def flatten_log_line(entry: dict[str, Any]) -> dict[str, Any]:
    """A log line of the log contract as one flat dict for the tests. Only non-envelope names are
    promoted: ``attributes`` and ``attributes.http`` are merged in under their own keys. An
    envelope field (``mckesson_logging.ENVELOPE_FIELDS``) is read from the top level only, so one
    misplaced into ``attributes`` is not seen and the test fails on it."""
    attributes = dict(entry.get("attributes") or {})
    http = attributes.pop("http", None)
    promoted = {**attributes, **(http if isinstance(http, dict) else {})}
    flat = {k: v for k, v in promoted.items() if k not in ENVELOPE_FIELDS}
    flat.update({k: v for k, v in entry.items() if k != "attributes"})
    return flat


def parse_log_lines(buffer: io.StringIO) -> list[dict[str, Any]]:
    """The JSON log lines written to ``buffer``, each flattened (see ``flatten_log_line``)."""
    return [
        flatten_log_line(json.loads(x)) for x in buffer.getvalue().splitlines() if x.startswith("{")
    ]
