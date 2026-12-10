from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from thirdparty_client.sinks import LocalFileSink, MemorySink, blob_path

RECORD: dict[str, Any] = {
    "time": "2026-12-10T09:30:15.123+00:00",
    "response_id": "11111111-2222-3333-4444-555555555555",
    "third_party_service": "npi_lookup",
}


def test_the_blob_path_follows_the_documented_layout() -> None:
    assert blob_path(RECORD) == (
        "thirdparty/npi_lookup/2026/12/10/093015123-11111111-2222-3333-4444-555555555555.json"
    )


def test_the_blob_path_is_dated_by_the_call_time_in_utc() -> None:
    record = {**RECORD, "time": "2026-12-10T23:30:00.000-05:00"}  # 04:30 UTC the next day
    assert blob_path(record).startswith("thirdparty/npi_lookup/2026/12/11/043000000-")


def test_the_blob_path_survives_hostile_values() -> None:
    record = {
        "time": "not a time",
        "response_id": "../../etc/passwd",
        "third_party_service": "../x",
    }
    path = blob_path(record)
    assert ".." not in path
    assert path.count("/") == 5
    assert path.startswith("thirdparty/x/")


def test_the_blob_path_without_any_fields_still_names_something() -> None:
    path = blob_path({})
    assert path.startswith("thirdparty/unknown/")
    assert path.endswith("-no-response-id.json")


def test_the_memory_sink_keeps_records() -> None:
    sink = MemorySink()
    sink.submit(RECORD)
    assert sink.records == [RECORD]


def test_the_local_sink_writes_the_record_at_the_blob_path(tmp_path: Path) -> None:
    LocalFileSink(tmp_path).submit(RECORD)
    written = tmp_path / blob_path(RECORD)
    assert json.loads(written.read_text(encoding="utf-8")) == RECORD


def test_the_local_sink_keeps_non_ascii_text_readable(tmp_path: Path) -> None:
    record = {**RECORD, "name": "José Müller"}
    LocalFileSink(tmp_path).submit(record)
    assert "José Müller" in (tmp_path / blob_path(record)).read_text(encoding="utf-8")


def test_the_local_sink_never_overwrites(tmp_path: Path) -> None:
    sink = LocalFileSink(tmp_path)
    sink.submit(RECORD)
    with pytest.raises(FileExistsError):
        sink.submit({**RECORD, "changed": True})
    stored = json.loads((tmp_path / blob_path(RECORD)).read_text(encoding="utf-8"))
    assert "changed" not in stored


def test_the_local_sink_stays_inside_its_folder(tmp_path: Path) -> None:
    root = tmp_path / "archive"
    LocalFileSink(root).submit({**RECORD, "response_id": "../../escape"})
    assert not (tmp_path / "escape.json").exists()
    assert [p for p in root.rglob("*.json")]
