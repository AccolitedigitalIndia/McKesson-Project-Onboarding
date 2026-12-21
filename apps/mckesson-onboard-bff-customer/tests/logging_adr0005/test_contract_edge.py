"""Edge cases of the log contract (MPL-1183): aliases, the http namespace, caps, timed_call."""

from __future__ import annotations

import asyncio
import io
import time
from typing import Any

import pytest
from mckesson_logging import get_logger, log_context, timed_call
from mckesson_logging.contract import MAX_ATTRIBUTES_BYTES, shape_contract

from .conftest import field, json_lines


def _last(log_output: io.StringIO, event: str) -> dict[str, Any]:
    return [e for e in json_lines(log_output) if e.get("event") == event][-1]


def _shape(**event_dict: Any) -> dict[str, Any]:
    return shape_contract(None, "info", {"event": "x", **event_dict})


# --- aliases: nothing is lost, the order is fixed ---


def test_an_alias_alone_is_written_under_the_standard_name() -> None:
    out = _shape(customer_id="B", onboarding_case_uid="C")
    assert out["tenant_id"] == "B" and out["onboarding_id"] == "C"
    assert "attributes" not in out


def test_the_canonical_field_wins_and_the_alias_is_kept_in_attributes() -> None:
    out = _shape(tenant_id="A", customer_id="B")
    assert out["tenant_id"] == "A"
    assert out["attributes"] == {"customer_id": "B"}
    out = _shape(tenant_id="A", tenant_uid="B")
    assert out["tenant_id"] == "A" and out["attributes"] == {"tenant_uid": "B"}
    out = _shape(onboarding_id="A", onboarding_case_uid="B")
    assert out["onboarding_id"] == "A" and out["attributes"] == {"onboarding_case_uid": "B"}


def test_two_aliases_pick_by_table_order_whatever_the_argument_order() -> None:
    for kwargs in (
        {"tenant_uid": "A", "customer_id": "B"},
        {"customer_id": "B", "tenant_uid": "A"},
    ):
        out = _shape(**kwargs)
        assert out["tenant_id"] == "A"
        assert out["attributes"] == {"customer_id": "B"}


def test_all_three_given_keep_the_canonical_and_both_aliases() -> None:
    out = _shape(customer_id="C", tenant_uid="B", tenant_id="A")
    assert out["tenant_id"] == "A"
    assert out["attributes"] == {"customer_id": "C", "tenant_uid": "B"}


def test_none_values_are_skipped() -> None:
    out = _shape(tenant_uid=None, customer_id="B")
    assert out["tenant_id"] == "B" and "attributes" not in out
    out = _shape(tenant_uid=None, customer_id=None)
    assert "tenant_id" not in out and "attributes" not in out
    out = _shape(tenant_id=None, customer_id="B")  # an empty canonical does not block an alias
    assert out["tenant_id"] == "B"


def test_a_bound_context_value_wins_over_an_alias(log_output: io.StringIO) -> None:
    with log_context(tenant_id="A"):
        get_logger("t").info("thing_done", customer_id="B")
    line = _last(log_output, "thing_done")
    assert line["tenant_id"] == "A" and line["attributes"] == {"customer_id": "B"}


# --- the http namespace ---


def test_request_fields_go_under_http() -> None:
    out = _shape(method="GET", path="/x", status_code=200)
    assert out["attributes"] == {"http": {"method": "GET", "path": "/x", "status_code": 200}}


def test_a_callers_http_dict_is_merged_into_a_copy() -> None:
    mine = {"retries": 1}
    attributes = {"http": mine}
    out = _shape(attributes=attributes, method="GET")
    assert out["attributes"]["http"] == {"method": "GET", "retries": 1}
    assert mine == {"retries": 1} and attributes == {"http": mine}  # nothing mutated
    assert out["attributes"]["http"] is not mine


def test_a_callers_http_key_wins_a_clash() -> None:
    out = _shape(method="GET", attributes={"http": {"method": "MINE"}})
    assert out["attributes"]["http"]["method"] == "MINE"


@pytest.mark.parametrize("value", ["text", 3, ["a"]])
def test_a_callers_http_that_is_not_a_dict_keeps_the_request_fields_flat(value: object) -> None:
    out = _shape(attributes={"http": value}, method="GET", path="/x")
    assert out["attributes"]["http"] == value
    assert out["attributes"]["http_request"] == {"method": "GET", "path": "/x"}


# --- limits ---


def test_a_tuple_key_does_not_lose_the_line(log_output: io.StringIO) -> None:
    get_logger("t").info("thing_done", data={("a", 1): "v"}, ok=1)
    line = _last(log_output, "thing_done")
    assert line["attributes"]["data"] == {"('a', 1)": "v"} and line["attributes"]["ok"] == 1


def test_a_huge_string_and_a_huge_list_stay_cheap_and_give_the_key_summary(
    log_output: io.StringIO,
) -> None:
    big_text = "x" * (5 * 1024 * 1024)
    big_list = list(range(2_000_000))
    started = time.monotonic()
    get_logger("t").info("thing_done", text=big_text, items=big_list, other=1)
    assert time.monotonic() - started < 2
    attributes = _last(log_output, "thing_done")["attributes"]
    assert attributes["truncated"] is True
    assert attributes["keys"] == ["items", "other", "text"]
    assert attributes["original_bytes"] > MAX_ATTRIBUTES_BYTES
    assert len(log_output.getvalue()) < 4096  # the value itself never reached the line


def test_a_value_under_the_cap_is_never_cut() -> None:
    text = "y" * (MAX_ATTRIBUTES_BYTES - 200)
    assert _shape(note=text)["attributes"] == {"note": text}


def test_an_invalid_enum_value_is_truncated_to_64_characters() -> None:
    out = _shape(category="z" * 5000)
    assert out["attributes"]["category_invalid"] == "z" * 64
    assert "category" not in out


# --- timed_call ---


def test_a_colliding_key_raises_the_original_exception_and_logs_the_helpers_outcome(
    log_output: io.StringIO,
) -> None:
    with (
        pytest.raises(ConnectionError),
        timed_call(get_logger("t"), "send_attempted", target_system="x", outcome="mine") as extra,
    ):
        extra["retry_count"] = 99
        extra["duration_ms"] = -1
        raise ConnectionError("down")
    line = _last(log_output, "send_attempted")
    assert line["outcome"] == "failure" and line["level"] == "error"
    assert line["retry_count"] == 0 and line["duration_ms"] >= 0
    assert line["error_type"] == "ConnectionError"


def test_a_colliding_key_on_success_logs_the_helpers_outcome(log_output: io.StringIO) -> None:
    with timed_call(get_logger("t"), "send_attempted", target_system="x", outcome="mine"):
        pass
    assert _last(log_output, "send_attempted")["outcome"] == "success"


async def test_a_cancelled_call_logs_a_warning_and_re_raises(log_output: io.StringIO) -> None:
    started = asyncio.Event()

    async def call() -> None:
        with timed_call(get_logger("t"), "okta_user_fetched", target_system="okta"):
            started.set()
            await asyncio.sleep(10)

    task = asyncio.ensure_future(call())
    await started.wait()
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    line = _last(log_output, "okta_user_fetched")
    assert line["level"] == "warning" and line["outcome"] == "failure"
    assert line["error_type"] == "CancelledError" and line["category"] == "integration"


def test_keyboard_interrupt_is_not_logged_and_passes_through(log_output: io.StringIO) -> None:
    with (
        pytest.raises(KeyboardInterrupt),
        timed_call(get_logger("t"), "okta_user_fetched", target_system="okta"),
    ):
        raise KeyboardInterrupt
    assert not [e for e in json_lines(log_output) if e.get("event") == "okta_user_fetched"]


# --- the test accessor does not hide a misplaced envelope field ---


def test_field_reads_an_envelope_field_from_the_top_level_only() -> None:
    assert field({"category": "request"}, "category") == "request"
    assert field({"attributes": {"category": "request"}}, "category") is None
    assert field({"attributes": {"http": {"outcome": "denied"}}}, "outcome") is None
    assert field({"attributes": {"queue": "a"}}, "queue") == "a"
    assert field({"attributes": {"http": {"path": "/x"}}}, "path") == "/x"
