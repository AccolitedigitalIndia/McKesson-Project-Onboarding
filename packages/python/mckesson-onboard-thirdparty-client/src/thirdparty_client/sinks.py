"""Where archive records go without Azure: memory (tests) and a folder (local development).

`LocalFileSink` is the stand-in for cold storage. It writes each record at the same path the Azure
backend uses as its blob name, so what is checked locally is what would be stored. It writes
synchronously and is for development only (`archive_setup` refuses it outside `ENVIRONMENT=local`).
"""

from __future__ import annotations

import json
import re
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

_UNSAFE = re.compile(r"[^A-Za-z0-9_-]")
_ID_LIMIT = 64


def _safe(value: object, fallback: str) -> str:
    """Letters, digits, underscores and dashes only: a value can never climb out of a folder."""
    return _UNSAFE.sub("", str(value or ""))[:_ID_LIMIT] or fallback


def _call_time(record: dict[str, Any]) -> datetime:
    raw = record.get("time")
    if isinstance(raw, str):
        try:
            parsed = datetime.fromisoformat(raw)
        except ValueError:
            return datetime.now(UTC)
        return parsed.astimezone(UTC) if parsed.tzinfo else parsed.replace(tzinfo=UTC)
    return datetime.now(UTC)


def blob_path(record: dict[str, Any]) -> str:
    """`thirdparty/{service}/{yyyy}/{MM}/{dd}/{HHmmssSSS}-{response_id}.json`, dated by the call
    time in the record. The response id is in the name, so an auditor finds a call by it."""
    when = _call_time(record)
    service = _safe(record.get("third_party_service"), "unknown")
    response_id = _safe(record.get("response_id"), "no-response-id")
    clock = f"{when:%H%M%S}{when.microsecond // 1000:03d}"
    return f"thirdparty/{service}/{when:%Y/%m/%d}/{clock}-{response_id}.json"


class MemorySink:
    def __init__(self) -> None:
        self.records: list[dict[str, Any]] = []

    def submit(self, record: dict[str, Any]) -> None:
        self.records.append(record)


class LocalFileSink:
    def __init__(self, root: Path) -> None:
        self._root = root

    def submit(self, record: dict[str, Any]) -> None:
        """Write the record; raises `FileExistsError` rather than replace an earlier one."""
        path = self._root / blob_path(record)
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("x", encoding="utf-8") as handle:  # "x": never replaces
            json.dump(record, handle, ensure_ascii=False, indent=2)
