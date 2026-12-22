"""Backend file logging: logs/onboard_logs.txt (config.log_file_path / _file_handler)."""

from __future__ import annotations

import json
import logging
from pathlib import Path

import pytest
from mckesson_logging import configure_logging, get_logger
from mckesson_logging.config import LOG_FILE_NAME, _repo_root, log_file_path


def _enable(monkeypatch: pytest.MonkeyPatch, directory: Path) -> None:
    monkeypatch.setenv("LOG_TO_FILE", "true")
    monkeypatch.setenv("LOG_DIR", str(directory))
    monkeypatch.setenv("LOG_FORMAT", "console")  # the terminal format must not change the file


def _stop(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LOG_TO_FILE", "false")
    configure_logging("INFO")  # closes the file handle (needed on Windows to remove tmp dirs)


def _flush() -> None:
    for handler in logging.getLogger().handlers:
        handler.flush()


def _file_handlers() -> list[logging.Handler]:
    return [h for h in logging.getLogger().handlers if isinstance(h, logging.FileHandler)]


def test_writes_masked_json_lines(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    _enable(monkeypatch, tmp_path)
    try:
        configure_logging("INFO")
        get_logger("t").info("lookup_done", note="sent to jane.doe@example.com", status=200)
        _flush()
        text = (tmp_path / LOG_FILE_NAME).read_text(encoding="utf-8")
    finally:
        _stop(monkeypatch)
    entry = json.loads(text.strip().splitlines()[-1])
    assert entry["event"] == "lookup_done" and entry["attributes"]["status"] == 200
    assert "jane.doe@example.com" not in text and "j***@e***.com" in text


def test_every_line_is_valid_json_even_for_multiline_exceptions(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    _enable(monkeypatch, tmp_path)
    try:
        configure_logging("INFO")
        try:
            raise ValueError("boom\nsecond line")
        except ValueError:
            get_logger("t").exception("failed_thing")
        _flush()
        lines = (tmp_path / LOG_FILE_NAME).read_text(encoding="utf-8").splitlines()
    finally:
        _stop(monkeypatch)
    assert lines and all(json.loads(line) for line in lines)


def test_log_lines_are_appended_not_overwritten(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    (tmp_path / LOG_FILE_NAME).write_text('{"event": "earlier_run"}\n', encoding="utf-8")
    _enable(monkeypatch, tmp_path)
    try:
        configure_logging("INFO")
        get_logger("t").info("later_run")
        _flush()
        events = [
            json.loads(x)["event"]
            for x in (tmp_path / LOG_FILE_NAME).read_text(encoding="utf-8").splitlines()
        ]
    finally:
        _stop(monkeypatch)
    assert events[0] == "earlier_run" and "later_run" in events


def test_creates_a_missing_directory(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    target = tmp_path / "nested" / "logs"
    _enable(monkeypatch, target)
    try:
        configure_logging("INFO")
        get_logger("t").info("created_dir")
        _flush()
        assert (target / LOG_FILE_NAME).is_file()
    finally:
        _stop(monkeypatch)


def test_can_be_turned_off(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    _enable(monkeypatch, tmp_path)
    monkeypatch.setenv("LOG_TO_FILE", "false")
    configure_logging("INFO")
    get_logger("t").info("not_written")
    assert not _file_handlers() and not list(tmp_path.iterdir())


@pytest.mark.parametrize("value", ["false", "False", "0", "no", "off"])
def test_every_falsey_spelling_disables_file_logging(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, value: str
) -> None:
    monkeypatch.setenv("LOG_TO_FILE", value)
    monkeypatch.setenv("LOG_DIR", str(tmp_path))
    assert log_file_path() is None


def test_default_location_is_the_repo_root_logs_folder(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LOG_TO_FILE", "true")
    monkeypatch.delenv("LOG_DIR", raising=False)
    root = _repo_root()
    assert root is not None and (root / "pnpm-workspace.yaml").is_file()
    assert log_file_path() == root / "logs" / "onboard_logs.txt"


def test_log_dir_overrides_the_default(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setenv("LOG_TO_FILE", "true")
    monkeypatch.setenv("LOG_DIR", str(tmp_path))
    assert log_file_path() == tmp_path / "onboard_logs.txt"


def test_unwritable_directory_falls_back_to_stdout_only(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    blocker = tmp_path / "afile"
    blocker.write_text("x")
    _enable(monkeypatch, blocker / "logs")  # a directory cannot be created under a file
    configure_logging("INFO")
    assert not _file_handlers()
    _stop(monkeypatch)


def test_reconfiguring_closes_the_previous_file_handle(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    _enable(monkeypatch, tmp_path)
    try:
        configure_logging("INFO")
        get_logger("t").info("first")
        first = _file_handlers()
        assert len(first) == 1
        configure_logging("INFO")
        assert len(_file_handlers()) == 1  # no handler leak
        assert first[0].stream is None  # the old handle was closed
    finally:
        _stop(monkeypatch)
