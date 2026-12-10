from __future__ import annotations

import base64
import json
from datetime import UTC, datetime
from typing import Any

import structlog
from structlog.testing import capture_logs
from thirdparty_client.archive import build_record, mask_query_url, safe_submit
from thirdparty_client.services import ThirdPartyService

NOW = datetime(2026, 12, 10, 9, 30, 15, 123000, tzinfo=UTC)


def _record(**overrides: Any) -> dict[str, Any]:
    args: dict[str, Any] = {
        "response_id": "11111111-2222-3333-4444-555555555555",
        "service": ThirdPartyService.NPI_LOOKUP,
        "method": "GET",
        "url": "https://npiregistry.cms.hhs.gov/api/?version=2.1&number=1467949560",
        "request_headers": {"User-Agent": "x", "Authorization": "Basic abc"},
        "status_code": 200,
        "response_headers": {"content-type": "application/json"},
        "body": b'{"result_count": 1, "results": [{"basic": {"first_name": "SHEKIERA"}}]}',
        "attempts": 1,
        "duration_ms": 12.345,
        "now": NOW,
    }
    args.update(overrides)
    return build_record(**args)


def test_the_record_has_the_documented_shape() -> None:
    record = _record()
    assert record["schema"] == 1
    assert record["time"] == "2026-12-10T09:30:15.123+00:00"
    assert record["response_id"] == "11111111-2222-3333-4444-555555555555"
    assert record["third_party_service"] == "npi_lookup"
    assert record["attempts"] == 1
    assert record["duration_ms"] == 12.3
    assert record["request"]["method"] == "GET"
    assert record["response"]["status_code"] == 200
    assert "failure" not in record


def test_a_json_body_is_stored_as_an_object_with_names_and_addresses_kept() -> None:
    record = _record()
    assert record["response"]["body_encoding"] == "json"
    assert record["response"]["body"]["results"][0]["basic"]["first_name"] == "SHEKIERA"


def test_secret_looking_headers_and_json_keys_are_masked() -> None:
    record = _record(
        body=b'{"access_token": "t0p", "number": "1467949560"}',
        response_headers={"Set-Cookie": "s=1", "content-type": "application/json"},
    )
    assert record["request"]["headers"]["Authorization"] == "***"
    assert record["response"]["headers"]["Set-Cookie"] == "***"
    assert record["response"]["body"] == {"access_token": "***", "number": "1467949560"}


def test_vendor_data_that_only_looks_like_a_secret_is_kept() -> None:
    """NPPES answers carry `code` (a taxonomy code), `credential` (QMHS) and `country_code`.
    Okta's masker treats a key named `code` as an OAuth code; here that would erase real data."""
    body = {
        "results": [
            {
                "basic": {"credential": "QMHS"},
                "taxonomies": [{"code": "171M00000X", "desc": "Case Manager", "license": None}],
                "other_names": [{"code": "1", "type": "Former Name"}],
                "addresses": [{"country_code": "US", "state": "OH"}],
            }
        ]
    }
    record = _record(body=json.dumps(body).encode())
    assert record["response"]["body"] == body


def test_secrets_inside_a_body_are_masked_at_any_depth() -> None:
    body = {"data": [{"client_secret": "s", "nested": {"Password": "p", "api-key": "k"}}]}
    record = _record(body=json.dumps(body).encode())
    assert record["response"]["body"] == {
        "data": [{"client_secret": "***", "nested": {"Password": "***", "api-key": "***"}}]
    }


def test_a_secret_in_the_query_is_masked_and_the_rest_kept() -> None:
    assert (
        mask_query_url("https://h.test/api/?api_key=abc&number=1467949560&version=2.1")
        == "https://h.test/api/?api_key=***&number=1467949560&version=2.1"
    )
    assert mask_query_url("https://h.test/api/") == "https://h.test/api/"


def test_a_non_json_text_body_is_stored_as_text() -> None:
    record = _record(body=b"<html>busy</html>")
    assert record["response"]["body_encoding"] == "text"
    assert record["response"]["body"] == "<html>busy</html>"


def test_a_binary_body_is_stored_as_base64() -> None:
    record = _record(body=b"\xff\xfe\x00")
    assert record["response"]["body_encoding"] == "base64"
    assert base64.b64decode(record["response"]["body"]) == b"\xff\xfe\x00"


def test_an_empty_body_is_stored_as_null() -> None:
    record = _record(body=b"")
    assert record["response"]["body"] is None
    assert record["response"]["body_encoding"] == "none"


def test_a_failure_has_no_response() -> None:
    record = _record(
        status_code=None, response_headers=None, body=None, failure="ConnectError", attempts=3
    )
    assert record["response"] is None
    assert record["failure"] == "ConnectError"
    assert record["attempts"] == 3


def test_a_too_large_response_keeps_its_status_and_the_failure() -> None:
    record = _record(body=None, failure="ThirdPartyResponseTooLarge")
    assert record["response"]["status_code"] == 200
    assert record["response"]["body"] is None
    assert record["failure"] == "ThirdPartyResponseTooLarge"


def test_the_request_id_comes_from_the_logging_context() -> None:
    structlog.contextvars.clear_contextvars()
    structlog.contextvars.bind_contextvars(request_id="req-42")
    try:
        assert _record()["request_id"] == "req-42"
    finally:
        structlog.contextvars.clear_contextvars()
    assert _record()["request_id"] is None


def test_the_service_name_comes_from_the_environment(monkeypatch: Any) -> None:
    monkeypatch.setenv("SERVICE_NAME", "bff-customer")
    assert _record()["service"] == "bff-customer"


def test_the_record_can_be_serialised() -> None:
    json.dumps(_record())
    json.dumps(_record(body=b"\xff"))


class _Boom:
    def submit(self, record: dict[str, Any]) -> None:
        raise RuntimeError("disk on fire: secret-detail")


def test_a_sink_that_raises_is_swallowed_and_logged_by_class_only() -> None:
    with capture_logs() as logs:
        safe_submit(_Boom(), {"response_id": "r"})
    assert [entry["event"] for entry in logs] == ["thirdparty_archive_failed"]
    assert logs[0]["error"] == "RuntimeError"
    assert "secret-detail" not in json.dumps(logs, default=str)


def test_no_sink_is_a_no_op() -> None:
    safe_submit(None, {"response_id": "r"})
