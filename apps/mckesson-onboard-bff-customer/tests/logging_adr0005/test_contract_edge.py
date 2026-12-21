"""Edge cases of the log contract (MPL-1183): aliases, the http namespace, caps, timed_call."""

from __future__ import annotations

import asyncio
import io
import logging
from enum import Enum
from typing import Any

import pytest
from mckesson_logging import get_logger, log_context, timed_call
from mckesson_logging.contract import (
    MAX_ATTRIBUTES_BYTES,
    limit_attributes,
    resolve_explicit_aliases,
    shape_contract,
)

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


def test_an_explicit_alias_beats_a_bound_canonical_field(log_output: io.StringIO) -> None:
    with log_context(tenant_id="A"):
        get_logger("t").info("thing_done", tenant_uid="B")
        get_logger("t").info("other_done", customer_id="B")
    for event in ("thing_done", "other_done"):
        line = _last(log_output, event)
        assert line["tenant_id"] == "B" and "attributes" not in line


def test_an_explicit_canonical_beats_an_explicit_alias_and_the_context(
    log_output: io.StringIO,
) -> None:
    with log_context(tenant_id="A"):
        get_logger("t").info("thing_done", tenant_id="C", tenant_uid="B")
    line = _last(log_output, "thing_done")
    assert line["tenant_id"] == "C" and line["attributes"] == {"tenant_uid": "B"}


def test_an_alias_bound_in_the_context_still_becomes_the_standard_name(
    log_output: io.StringIO,
) -> None:
    with log_context(customer_id="B"):
        get_logger("t").info("thing_done")
    line = _last(log_output, "thing_done")
    assert line["tenant_id"] == "B" and "customer_id" not in line and "attributes" not in line


def test_resolve_explicit_aliases_leaves_other_keys_alone() -> None:
    record = object()
    event = {"event": "x", "_record": record, "_from_structlog": False, "queue": "q"}
    out = resolve_explicit_aliases(None, "info", dict(event))
    assert out["_record"] is record and out["queue"] == "q" and set(out) == set(event)
    out = resolve_explicit_aliases(None, "info", {"event": "x", "tenant_uid": None})
    assert out == {"event": "x", "tenant_uid": None}  # a None alias is left for shape_contract


def test_a_stdlib_line_is_not_changed_by_the_alias_step(log_output: io.StringIO) -> None:
    logging.getLogger("foreign").warning("plain message")
    line = _last(log_output, "plain message")
    assert line["logger"] == "foreign" and "tenant_id" not in line


def test_an_alias_with_the_value_of_the_canonical_field_is_dropped() -> None:
    out = _shape(onboarding_id="C1", onboarding_case_uid="C1")
    assert out["onboarding_id"] == "C1" and "attributes" not in out
    out = _shape(tenant_id="7", customer_id=7)  # compared as text
    assert "attributes" not in out
    out = _shape(onboarding_id="C1", onboarding_case_uid="C2")
    assert out["attributes"] == {"onboarding_case_uid": "C2"}


def test_a_bound_case_and_the_same_explicit_alias_are_written_once(
    log_output: io.StringIO,
) -> None:
    with log_context(onboarding_id="C1"):
        get_logger("t").info("thing_done", onboarding_case_uid="C1")
    line = _last(log_output, "thing_done")
    assert line["onboarding_id"] == "C1" and "attributes" not in line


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
    get_logger("t").info("thing_done", text=big_text, items=big_list, other=1)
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


class _Bad:
    """An object whose text cannot be made."""

    def __str__(self) -> str:
        raise RuntimeError("no str")

    __repr__ = __str__


def test_an_unrenderable_value_does_not_raise_and_the_line_is_written(
    log_output: io.StringIO,
) -> None:
    get_logger("t").info("thing_done", k=_Bad(), ok=1)
    attributes = _last(log_output, "thing_done")["attributes"]
    assert attributes["ok"] == 1 and attributes["k"] == "<_Bad>"


def test_an_unrenderable_key_does_not_raise(log_output: io.StringIO) -> None:
    get_logger("t").info("thing_done", attributes={_Bad(): 1, "ok": 2})
    attributes = _last(log_output, "thing_done")["attributes"]
    assert attributes == {"<_Bad>": 1, "ok": 2}


def test_an_unrenderable_category_does_not_raise(log_output: io.StringIO) -> None:
    get_logger("t").info("thing_done", category=_Bad())
    line = _last(log_output, "thing_done")
    assert "category" not in line and line["attributes"] == {"category_invalid": "<_Bad>"}


def test_a_failure_while_measuring_gives_the_summary_not_an_exception(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def boom(*_a: Any, **_k: Any) -> str:
        raise RuntimeError("dump failed")

    monkeypatch.setattr("mckesson_logging.contract.json.dumps", boom)
    out = limit_attributes({"a": 1})
    assert out["truncated"] is True and out["keys"] == ["a"]  # the key names are still listed
    assert out["error"] == "RuntimeError" and "dump failed" not in str(out)
    assert isinstance(out["original_bytes"], int)


def test_a_too_big_summary_has_no_error_field() -> None:
    out = limit_attributes({"a": "x" * (MAX_ATTRIBUTES_BYTES + 1)})
    assert out["truncated"] is True and out["keys"] == ["a"] and "error" not in out


def test_keys_that_cannot_be_listed_fall_back_to_the_marker() -> None:
    assert limit_attributes(_BadItems(a=1))["keys"] == ["<unrenderable>"]


class _BadItems(dict):  # type: ignore[type-arg]
    def keys(self) -> Any:
        raise ValueError("keys")

    def items(self) -> Any:
        raise ValueError("items")

    def __iter__(self) -> Any:
        raise ValueError("iter")


def test_a_dict_subclass_that_raises_in_attributes_does_not_raise() -> None:
    out = shape_contract(None, "i", {"event": "x", "attributes": _BadItems(a=1)})
    assert out["attributes"] == {"value": "{'a': 1}"}


def test_a_dict_subclass_that_raises_under_http_does_not_raise() -> None:
    out = shape_contract(
        None, "i", {"event": "x", "method": "G", "attributes": {"http": _BadItems(a=1)}}
    )
    assert out["attributes"]["http"] == {"value": "{'a': 1}"}
    assert out["attributes"]["http_request"] == {"method": "G"}


def test_a_dict_subclass_that_raises_still_writes_a_line(log_output: io.StringIO) -> None:
    get_logger("t").info("thing_done", attributes=_BadItems(a=1))
    get_logger("t").info("other_done", attributes={"http": _BadItems(a=1)}, method="G")
    assert _last(log_output, "thing_done")["attributes"] == {"value": "{'a': 1}"}
    assert _last(log_output, "other_done")["attributes"]["http_request"] == {"method": "G"}


def test_a_nested_dict_subclass_that_raises_gives_the_summary(log_output: io.StringIO) -> None:
    get_logger("t").info("thing_done", deep=_BadItems(a=1), ok=1)
    attributes = _last(log_output, "thing_done")["attributes"]
    assert attributes["truncated"] is True and attributes["error"] == "ValueError"
    assert attributes["keys"] == ["deep", "ok"]


def test_an_enum_field_whose_value_attribute_raises_does_not_raise() -> None:
    class Weird(Enum):
        A = "x"

        @property
        def value(self) -> Any:  # type: ignore[override]
            raise RuntimeError("no value")

    out = _shape(category=Weird.A)
    assert "category" not in out and "category_invalid" in out["attributes"]


def test_a_set_is_written_in_a_stable_order() -> None:
    assert limit_attributes({"s": {"b", "c", "a"}}) == {"s": ["a", "b", "c"]}
    assert limit_attributes({"s": {3, 1, "a"}}) == {"s": [1, 3, "a"]}  # mixed types: no TypeError


def test_the_first_alias_in_table_order_is_used(log_output: io.StringIO) -> None:
    get_logger("t").info("thing_done", customer_id="B", tenant_uid="A")
    line = _last(log_output, "thing_done")
    assert line["tenant_id"] == "A"  # tenant_uid comes before customer_id in the table
    assert line["attributes"] == {"customer_id": "B"}


def test_a_failing_log_call_in_timed_call_is_reported_once_on_stderr(
    capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("mckesson_logging.calls._failure_reported", False)

    class Broken:
        def info(self, *_a: Any, **_k: Any) -> None:
            raise KeyError("secret@example.com")

    for _ in range(2):
        with timed_call(Broken(), "thing_done", target_system="okta"):
            pass
    err = capsys.readouterr().err
    assert err.count("mckesson_logging: a log call failed (KeyError)") == 1
    assert "secret" not in err and "further failures are not reported" in err


def test_attributes_that_is_not_a_dict_is_kept_under_value() -> None:
    assert _shape(attributes="text")["attributes"] == {"value": "text"}
    assert _shape(attributes=[1, 2])["attributes"] == {"value": [1, 2]}
    assert "attributes" not in _shape(attributes=None)


def test_non_finite_floats_are_written_as_text(log_output: io.StringIO) -> None:
    get_logger("t").info("thing_done", a=float("nan"), b=float("inf"), c=[-float("inf")], d=1.5)
    attributes = _last(log_output, "thing_done")["attributes"]
    assert attributes == {"a": "NaN", "b": "inf", "c": ["-inf"], "d": 1.5}
    assert "NaN" not in log_output.getvalue().replace('"NaN"', "")  # no bare NaN token


def test_a_huge_int_does_not_raise_and_is_charged_its_size(log_output: io.StringIO) -> None:
    get_logger("t").info("thing_done", n=10**5000, small=2**40)
    attributes = _last(log_output, "thing_done")["attributes"]
    assert attributes["n"] == "<int of 5001 digits>" and attributes["small"] == 2**40
    big_ints = {f"k{i}": 10**3000 for i in range(4)}  # 12,000 digits: over the cap
    assert limit_attributes(big_ints)["truncated"] is True


def test_dict_keys_that_collide_after_coercion_are_both_kept() -> None:
    out = _shape(data={1: "int", "1": "text", 1.5: "float"})
    assert out["attributes"]["data"] == {"1": "int", "1_2": "text", "1.5": "float"}
    out = _shape(data={"1": "text", 1: "int"})
    assert out["attributes"]["data"] == {"1": "text", "1_2": "int"}


@pytest.mark.parametrize("field_name", ["category", "outcome", "actor_type"])
def test_a_none_enum_field_is_skipped(field_name: str) -> None:
    out = _shape(**{field_name: None})
    assert field_name not in out and "attributes" not in out


def test_an_object_is_cut_at_256_characters_but_a_string_is_not() -> None:
    class Long:
        def __str__(self) -> str:
            return "z" * 10_000

    attributes = _shape(obj=Long(), text="t" * 1000)["attributes"]
    assert attributes["obj"] == "z" * 256 and attributes["text"] == "t" * 1000


def test_many_objects_pay_a_flat_cost_and_hit_the_cap() -> None:
    out = _shape(items=[object() for _ in range(500)])["attributes"]
    assert out["truncated"] is True and out["keys"] == ["items"]


def test_underscore_keys_pass_through_untouched() -> None:
    record, marker = object(), {"x": 1}
    out = _shape(_record=record, _from_structlog=True, _other=marker)
    assert out["_record"] is record and out["_from_structlog"] is True
    assert out["_other"] is marker and "attributes" not in out


# --- timed_call ---


class _FailingLogger:
    def __getattr__(self, _name: str) -> Any:
        def fail(*_a: Any, **_k: Any) -> None:
            raise RuntimeError("logger down")

        return fail


def test_a_failing_logger_does_not_replace_the_original_exception() -> None:
    with (
        pytest.raises(ConnectionError, match="down"),
        timed_call(_FailingLogger(), "send_attempted", target_system="x"),
    ):
        raise ConnectionError("down")
    with (
        pytest.raises(ConnectionError, match="down"),
        timed_call(_FailingLogger(), "send_attempted", target_system="x", will_retry=True),
    ):
        raise ConnectionError("down")


def test_a_failing_logger_does_not_break_a_successful_call() -> None:
    with timed_call(_FailingLogger(), "send_attempted", target_system="x"):
        pass


def test_a_callers_exc_info_is_ignored_on_every_path(log_output: io.StringIO) -> None:
    with timed_call(get_logger("t"), "send_attempted", target_system="x", exc_info=True):
        pass
    assert "exception" not in _last(log_output, "send_attempted")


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


# --- a str subclass from __str__, and raw objects in envelope fields ---


class _BadStrSubclass(str):
    def __getitem__(self, _index: object) -> str:  # a slice of it raises
        raise RuntimeError("boom")


class _ReturnsBadStr:
    def __str__(self) -> str:
        return _BadStrSubclass("x")


class _RaisingStr:
    def __str__(self) -> str:
        raise RuntimeError("no str")


def test_a_str_subclass_returned_by_dunder_str_cannot_raise_out_of_the_processor() -> None:
    shaped = shape_contract(None, "i", {"event": "x", "category": _ReturnsBadStr()})
    assert "category" not in shaped
    assert shaped["attributes"]["category_invalid"] == "x"


def test_a_raw_object_in_an_envelope_field_is_written_as_text(log_output: io.StringIO) -> None:
    get_logger("t").info("x", tenant_id=_RaisingStr(), user_id=_ReturnsBadStr(), request_id=3)
    line = json_lines(log_output)[-1]
    assert line["tenant_id"] == "<_RaisingStr>"
    assert line["user_id"] == "x"
    assert line["request_id"] == 3  # a plain scalar is kept as it is


def test_a_raw_object_passed_as_an_alias_is_written_as_text(log_output: io.StringIO) -> None:
    get_logger("t").info("x", customer_id=_RaisingStr())
    assert json_lines(log_output)[-1]["tenant_id"] == "<_RaisingStr>"
