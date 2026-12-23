"""The log contract (MPL-1183): one envelope, one open ``attributes`` field, closed vocabularies."""

from __future__ import annotations

import io
import logging

import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient
from mckesson_logging import (
    ENVELOPE_FIELDS,
    LOG_SCHEMA_VERSION,
    CorrelationMiddleware,
    get_logger,
    log_context,
    register_access_denied_handler,
    timed_call,
)
from mckesson_logging.contract import (
    MAX_ATTRIBUTES_BYTES,
    MAX_ATTRIBUTES_DEPTH,
    Category,
    Outcome,
)

from .conftest import field, json_lines


def _last(log_output: io.StringIO, event: str) -> dict[str, object]:
    return [e for e in json_lines(log_output) if e.get("event") == event][-1]


def test_every_line_has_the_envelope_and_the_schema_version(log_output: io.StringIO) -> None:
    get_logger("t").info("thing_done")
    line = _last(log_output, "thing_done")
    for name in ("timestamp", "level", "service", "env", "version", "logger", "event"):
        assert line[name], name
    assert line["log_schema_version"] == LOG_SCHEMA_VERSION
    assert "attributes" not in line  # nothing extra, so no empty object


def test_an_unknown_field_goes_into_attributes_not_the_top_level(log_output: io.StringIO) -> None:
    get_logger("t").info("thing_done", queue="intake", attempts=3, nested={"a": {"b": 1}})
    line = _last(log_output, "thing_done")
    assert line["attributes"] == {"queue": "intake", "attempts": 3, "nested": {"a": {"b": 1}}}
    assert "queue" not in line and "attempts" not in line


def test_the_top_level_only_ever_holds_envelope_fields(log_output: io.StringIO) -> None:
    get_logger("t").info("thing_done", whatever="x", category=Category.BUSINESS, retry_count=2)
    assert set(_last(log_output, "thing_done")) <= ENVELOPE_FIELDS


def test_envelope_fields_stay_at_the_top_level(log_output: io.StringIO) -> None:
    get_logger("t").info(
        "thing_done",
        onboarding_id="case-1",
        tenant_id="tenant-1",
        duration_ms=12.5,
        retry_count=2,
        target_system="okta",
        outcome=Outcome.SUCCESS,
    )
    line = _last(log_output, "thing_done")
    assert line["onboarding_id"] == "case-1" and line["tenant_id"] == "tenant-1"
    assert line["duration_ms"] == 12.5 and line["retry_count"] == 2
    assert line["target_system"] == "okta" and line["outcome"] == "success"


def test_an_explicit_attributes_object_is_merged_and_wins_on_a_clash(
    log_output: io.StringIO,
) -> None:
    get_logger("t").info("thing_done", attributes={"a": 1, "b": 2}, b=99, c=3)
    assert _last(log_output, "thing_done")["attributes"] == {"a": 1, "b": 2, "c": 3}


def test_a_value_outside_the_closed_list_is_kept_but_not_indexed(log_output: io.StringIO) -> None:
    get_logger("t").info("thing_done", category="made_up", outcome="great")
    line = _last(log_output, "thing_done")
    assert "category" not in line and "outcome" not in line
    assert line["attributes"] == {"category_invalid": "made_up", "outcome_invalid": "great"}


def test_a_plain_string_with_a_valid_value_is_accepted(log_output: io.StringIO) -> None:
    get_logger("t").info("thing_done", category="job", outcome="retry")
    line = _last(log_output, "thing_done")
    assert line["category"] == "job" and line["outcome"] == "retry"


def test_request_fields_are_namespaced_under_http(log_output: io.StringIO) -> None:
    get_logger("t").info("thing_done", method="GET", path="/x", status_code=200)
    line = _last(log_output, "thing_done")
    assert line["attributes"] == {"http": {"method": "GET", "path": "/x", "status_code": 200}}


def test_attributes_are_masked_like_every_other_field(log_output: io.StringIO) -> None:
    get_logger("t").info(
        "thing_done",
        contact_email="jane.doe@example.com",
        note="mail jane.doe@example.com password=hunter2",
        nested={"api_key": "abc", "ok": "fine"},
    )
    text = log_output.getvalue()
    assert "jane.doe@example.com" not in text and "hunter2" not in text and '"abc"' not in text
    attributes = _last(log_output, "thing_done")["attributes"]
    assert isinstance(attributes, dict)
    assert attributes["nested"]["ok"] == "fine"


def test_attributes_are_capped_in_depth(log_output: io.StringIO) -> None:
    deep: dict[str, object] = {"leaf": 1}
    for _ in range(MAX_ATTRIBUTES_DEPTH + 2):
        deep = {"x": deep}
    get_logger("t").info("thing_done", deep=deep)
    assert "TRUNCATED" in log_output.getvalue()
    assert '"leaf"' not in log_output.getvalue()


def test_oversized_attributes_keep_only_the_key_names(log_output: io.StringIO) -> None:
    get_logger("t").info("thing_done", big="x" * (MAX_ATTRIBUTES_BYTES + 1), other=1)
    attributes = _last(log_output, "thing_done")["attributes"]
    assert isinstance(attributes, dict)
    assert attributes["truncated"] is True
    assert attributes["keys"] == ["big", "other"]
    assert attributes["original_bytes"] > MAX_ATTRIBUTES_BYTES


def test_a_foreign_library_line_gets_the_contract_too(log_output: io.StringIO) -> None:
    logging.getLogger("thirdparty").warning("library said something")
    line = _last(log_output, "library said something")
    assert line["log_schema_version"] == LOG_SCHEMA_VERSION and line["level"] == "warning"


# --- context ---


def test_log_context_binds_the_case_reference_and_restores_it(log_output: io.StringIO) -> None:
    log = get_logger("t")
    with log_context(onboarding_id="case-7", tenant_id="t-1", skipped=None):
        log.info("inside")
    log.info("outside")
    inside, outside = _last(log_output, "inside"), _last(log_output, "outside")
    assert inside["onboarding_id"] == "case-7" and inside["tenant_id"] == "t-1"
    assert "skipped" not in str(inside)
    assert "onboarding_id" not in outside


# --- outbound calls (AC3) ---


def test_a_successful_call_logs_outcome_duration_and_retry_count(log_output: io.StringIO) -> None:
    with timed_call(
        get_logger("t"), "okta_user_fetched", target_system="okta", retry_count=2
    ) as extra:
        extra["status"] = 200
    line = _last(log_output, "okta_user_fetched")
    assert line["level"] == "info" and line["category"] == "integration"
    assert line["outcome"] == "success" and line["target_system"] == "okta"
    assert line["retry_count"] == 2 and isinstance(line["duration_ms"], int | float)
    assert line["attributes"] == {"status": 200}


def test_a_failed_call_that_will_be_retried_is_a_warning(log_output: io.StringIO) -> None:
    with (
        pytest.raises(TimeoutError),
        timed_call(
            get_logger("t"),
            "send_attempted",
            target_system="docusign",
            retry_count=1,
            will_retry=True,
        ),
    ):
        raise TimeoutError("slow")
    line = _last(log_output, "send_attempted")
    assert line["level"] == "warning" and line["outcome"] == "retry"
    assert line["retry_count"] == 1 and line["error_type"] == "TimeoutError"


def test_a_failed_call_with_no_retry_left_is_an_error_with_the_exception(
    log_output: io.StringIO,
) -> None:
    with (
        pytest.raises(ConnectionError),
        timed_call(get_logger("t"), "send_attempted", target_system="docusign", retry_count=5),
    ):
        raise ConnectionError("down")
    line = _last(log_output, "send_attempted")
    assert line["level"] == "error" and line["outcome"] == "failure"
    assert line["retry_count"] == 5 and "ConnectionError" in str(line["exception"])


# --- the decisions on the built-in lines ---


def _app() -> FastAPI:
    app = FastAPI()
    app.add_middleware(CorrelationMiddleware)
    register_access_denied_handler(app)

    @app.get("/denied")
    async def denied() -> None:
        raise HTTPException(status_code=403, detail="nope")

    @app.get("/ok")
    async def ok() -> dict[str, str]:
        return {"ok": "1"}

    return app


def test_access_denied_is_info_with_the_security_category(log_output: io.StringIO) -> None:
    TestClient(_app()).get("/denied")
    line = _last(log_output, "access_denied")
    assert line["level"] == "info"
    assert line["category"] == "security" and line["outcome"] == "denied"


def test_request_completed_carries_category_and_outcome(log_output: io.StringIO) -> None:
    client = TestClient(_app())
    client.get("/ok")
    client.get("/denied")
    done = [e for e in json_lines(log_output) if e.get("event") == "request_completed"]
    assert [(e["category"], e["outcome"]) for e in done] == [
        ("request", "success"),
        ("request", "denied"),
    ]
    assert field(done[0], "status_code") == 200


def test_an_unhandled_exception_is_an_error_in_the_error_category(
    log_output: io.StringIO,
) -> None:
    app = FastAPI()
    app.add_middleware(CorrelationMiddleware)

    @app.get("/boom")
    async def boom() -> None:
        raise RuntimeError("x")

    TestClient(app, raise_server_exceptions=False).get("/boom")
    line = _last(log_output, "unhandled_exception")
    assert line["level"] == "error" and line["category"] == "error"
    assert line["outcome"] == "failure"
