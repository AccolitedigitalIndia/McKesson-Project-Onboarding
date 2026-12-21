"""A caller's kwarg named like an envelope identity field never overwrites the envelope."""

from __future__ import annotations

import io

import pytest
from mckesson_logging import get_logger
from mckesson_logging.contract import reserve_identity_fields

from .conftest import json_lines


def _last(log_output: io.StringIO) -> dict[str, object]:
    return json_lines(log_output)[-1]


def test_a_service_kwarg_does_not_become_the_emitting_service(
    log_output: io.StringIO, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("SERVICE_NAME", "the-emitter")
    get_logger("t").info("outbound_call_made", service="downstream")
    line = _last(log_output)
    assert line["service"] == "the-emitter"
    assert line["attributes"] == {"service": "downstream"}


def test_an_env_kwarg_does_not_become_the_envelope_env(
    log_output: io.StringIO, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("ENVIRONMENT", "dev")
    get_logger("t").info("x", env="elsewhere")
    line = _last(log_output)
    assert line["env"] == "dev"
    assert line["attributes"] == {"env": "elsewhere"}


def test_a_filename_kwarg_is_kept_and_the_envelope_names_the_call_site(
    log_output: io.StringIO,
) -> None:
    get_logger("t").info("document_uploaded", filename="upload.pdf", lineno=7, func_name="f")
    line = _last(log_output)
    assert line["attributes"] == {"filename": "upload.pdf", "lineno": 7, "func_name": "f"}
    assert line["filename"] == "test_identity_fields.py"
    assert line["lineno"] != 7
    assert line["func_name"] == "test_a_filename_kwarg_is_kept_and_the_envelope_names_the_call_site"


def test_the_moved_fields_merge_into_an_explicit_attributes_object(
    log_output: io.StringIO,
) -> None:
    get_logger("t").info(
        "x", service="downstream", attributes={"queue": "a", "service": "explicit"}, other=1
    )
    line = _last(log_output)
    # an entry the caller put in attributes itself wins
    assert line["attributes"] == {"service": "explicit", "queue": "a", "other": 1}


def test_the_version_can_still_be_set_by_a_start_up_line(log_output: io.StringIO) -> None:
    get_logger("t").info("started", version="9.9.9")
    line = _last(log_output)
    assert line["version"] == "9.9.9"
    assert "attributes" not in line


def test_a_line_without_those_names_is_left_alone() -> None:
    event = {"event": "x", "queue": "a"}
    assert reserve_identity_fields(None, "info", event) == {"event": "x", "queue": "a"}


class _HostileDict(dict):  # type: ignore[type-arg]
    def items(self):  # type: ignore[no-untyped-def]
        raise RuntimeError("no items")


def test_hostile_attributes_do_not_raise(log_output: io.StringIO) -> None:
    get_logger("t").info("x", service="downstream", attributes=_HostileDict(a=1))
    line = _last(log_output)
    assert line["service"] != "downstream"
    assert line["attributes"]["service"] == "downstream"  # type: ignore[index]


def test_attributes_that_are_not_a_dict_are_kept_under_value(log_output: io.StringIO) -> None:
    get_logger("t").info("x", service="downstream", attributes="text")
    assert _last(log_output)["attributes"] == {"service": "downstream", "value": "text"}
