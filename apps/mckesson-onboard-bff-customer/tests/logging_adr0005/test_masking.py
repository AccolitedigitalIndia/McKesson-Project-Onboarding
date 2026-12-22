"""AC5: personal information and secrets are masked when logged."""

from __future__ import annotations

import io
import json
import logging
import time
import uuid

import pytest
from fastapi.testclient import TestClient
from mckesson_logging import configure_logging, get_logger, scrub
from mckesson_logging.masking import REDACTED, mask_text

from .conftest import field, json_lines


def test_sensitive_keys_are_redacted() -> None:
    out = scrub(
        {"email": "a@b.com", "nested": {"password": "x", "Authorization": "Bearer y"}, "ok": 1}
    )
    assert out == {
        "email": REDACTED,
        "nested": {"password": REDACTED, "Authorization": REDACTED},
        "ok": 1,
    }


def test_key_suffixes_are_redacted_but_operational_fields_are_not() -> None:
    out = scrub(
        {
            "contact_email": "a@b.com",
            "display_name": "Dr. Amit Patel",
            "okta_login": "apatel",
            "business_name": "Patel Ophthalmology",
            "access_token": "t",
            "db_password": "p",
            "func_name": "submit",
            "input_tokens": 1200,
            "duration_ms": 3.2,
        }
    )
    assert out == {
        "contact_email": REDACTED,
        "display_name": REDACTED,
        "okta_login": REDACTED,
        "business_name": REDACTED,
        "access_token": REDACTED,
        "db_password": REDACTED,
        "func_name": "submit",
        "input_tokens": 1200,
        "duration_ms": 3.2,
    }


@pytest.mark.parametrize(
    ("raw", "masked"),
    [
        ("contact jane.doe@example.com now", "contact j***@e***.com now"),
        (
            "GET /auth/login?login_hint=jane.doe%40example.com 302",
            "GET /auth/login?login_hint=j***@e***.com 302",
        ),
        ("call (614) 555-0142", "call ***-***-0142"),
        ("call 614-555-0142", "call ***-***-0142"),
        ("ssn 123-45-6789", f"ssn {REDACTED}"),
        ("dea AB1234567", "dea *****4567"),
    ],
)
def test_pii_values_in_free_text_are_masked(raw: str, masked: str) -> None:
    assert mask_text(raw) == masked


def test_non_pii_text_is_untouched() -> None:
    text = "request_completed duration_ms=12.5 trace 4bf92f3577b34da6a3ce929d0e0e4736"
    assert mask_text(text) == text


def test_iso_timestamps_and_ids_are_not_mistaken_for_ssn_or_phone() -> None:
    text = "at 2026-11-20T07:58:33.350998Z id 1791296067141139200 uid 00u1a2b3c4d5e6f7g8h9"
    assert mask_text(text) == text


@pytest.mark.parametrize(
    ("raw", "must_not_contain"),
    [
        ("connect failed postgresql://svc:S3cr3tPw@db.example.com:5432/app", "S3cr3tPw"),
        ("header Authorization: Bearer abcDEF123456789xyz", "abcDEF123456789xyz"),
        (
            "jwt eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxMjM0NTY3ODkwIn0.dBjftJeZ4CVPmB92K27uhbUJU1p1r",
            "eyJzdWIi",
        ),
        ("key sk-ant-api03-abcdefghijklmnopqrstuv", "abcdefghijklmnop"),
        ("login failed password=hunter2 user=x", "hunter2"),
        ("call (555)123-4567 now", "123-4567"),
    ],
)
def test_secrets_and_phone_shapes_in_text_are_masked(raw: str, must_not_contain: str) -> None:
    assert must_not_contain not in mask_text(raw)


def test_scrub_masks_exceptions_and_other_objects() -> None:
    out = scrub({"error": ValueError("bad value for jane.doe@example.com"), "ids": {"a@b.com"}})
    dumped = json.dumps(out)
    assert "jane.doe@example.com" not in dumped and "a@b.com" not in dumped


def test_scrub_leaves_scalars_alone() -> None:
    assert scrub({"n": 1, "f": 2.5, "b": True, "none": None}) == {
        "n": 1,
        "f": 2.5,
        "b": True,
        "none": None,
    }


def test_masking_is_linear_on_adversarial_input() -> None:
    started = time.monotonic()
    out = mask_text("a." * 100_000 + "x+" * 100_000)
    assert time.monotonic() - started < 1.0
    assert "[TRUNCATED" in out


# Name -> payload. Built at import (not passed as parametrize values) so pytest ids stay short.
_ADVERSARIAL = {
    "at_signs": "@" * 150_000,
    "dsn_markers": "://" * 60_000,
    "token_pairs": "token=" * 40_000,
    "digit_run": "1" * 150_000,
    "bearer_words": "Bearer " * 20_000,
    "jwt_prefix": "eyJ" + "a." * 60_000,
}


@pytest.mark.parametrize("name", sorted(_ADVERSARIAL))
def test_masking_does_not_backtrack_catastrophically(name: str) -> None:
    started = time.monotonic()
    mask_text(_ADVERSARIAL[name])
    assert time.monotonic() - started < 1.0


def test_exception_object_in_a_log_event_is_masked(log_output: io.StringIO) -> None:
    get_logger("t").error("lookup_failed", error=ValueError("no record for jane.doe@example.com"))
    assert "jane.doe@example.com" not in log_output.getvalue()


def test_foreign_stdlib_logs_are_json_and_masked(log_output: io.StringIO) -> None:
    logging.getLogger("thirdparty").warning("lookup failed for jane.doe@example.com")
    out = log_output.getvalue()
    assert "jane.doe@example.com" not in out and "j***@e***.com" in out
    assert json_lines(log_output)[-1]["logger"] == "thirdparty"


def test_uvicorn_loggers_are_routed_through_json_masking(log_output: io.StringIO) -> None:
    # Reproduce uvicorn's own setup: a plain handler and propagate=False.
    plain = logging.StreamHandler(io.StringIO())
    for name in ("uvicorn", "uvicorn.error", "uvicorn.access"):
        lg = logging.getLogger(name)
        lg.handlers = [plain]
        lg.propagate = False
    configure_logging("INFO")  # what the app does at import, after uvicorn configured itself
    root = logging.getLogger()
    handler = logging.StreamHandler(log_output)
    handler.setFormatter(root.handlers[0].formatter)
    root.addHandler(handler)

    logging.getLogger("uvicorn.error").error("bad request from jane.doe@example.com")
    logging.getLogger("uvicorn.access").info("GET /me?email=jane.doe@example.com 200")

    lines = json_lines(log_output)
    assert len(lines) == 2
    assert all(str(line["logger"]).startswith("uvicorn") for line in lines)
    assert "jane.doe@example.com" not in log_output.getvalue()


def test_disabled_uvicorn_access_log_stays_disabled(log_output: io.StringIO) -> None:
    access = logging.getLogger("uvicorn.access")
    access.handlers = []  # what `--no-access-log` leaves behind
    access.propagate = False
    configure_logging("INFO")
    assert access.propagate is False and not access.hasHandlers()
    access.propagate = True  # leave global logging state clean for other tests


def test_tax_id_and_ein_are_redacted_in_logs() -> None:
    out = scrub(
        {"tax_id": "12-3456789", "ein": "12-3456789", "retail": "kept", "customer_ein": "1"}
    )
    assert out == {
        "tax_id": REDACTED,
        "ein": REDACTED,
        "retail": "kept",
        "customer_ein": REDACTED,
    }


# --- identifiers in the request path (/brokers/credit/{tax_id}, /accreditation/{npi}, /dea/..) ---

LOOKUPS = [
    ("credit", "12-3456789"),  # an EIN
    ("credit", "123456789"),  # a bare 9-digit tax id
    ("accreditation", "1234567890"),  # an NPI
    ("dea", "AB1234563"),  # a DEA number
]


@pytest.mark.parametrize(("kind", "value"), LOOKUPS)
def test_free_text_masks_a_broker_lookup_path(kind: str, value: str) -> None:
    line = f'127.0.0.1:54321 - "GET /brokers/{kind}/{value} HTTP/1.1" 200'
    masked = mask_text(line)
    assert value not in masked
    assert f"/brokers/{kind}/{REDACTED}" in masked


def test_mask_text_masks_an_ein_and_leaves_ordinary_paths_alone() -> None:
    assert "12-3456789" not in mask_text("tax id 12-3456789 looked up")
    for kept in (
        "GET /customer/cust-patel-ophthalmology HTTP/1.1",
        "GET /onboarding/0f8fad5b-d9cb-469f-a165-70867728950e/status",
        "GET /brokers/credit HTTP/1.1",
        "epoch 1764460800 and id 1234567890",  # bare digit runs stay unmasked by design
    ):
        assert mask_text(kept) == kept


@pytest.mark.parametrize(("kind", "value"), LOOKUPS)
def test_a_broker_lookup_writes_no_log_line_with_the_raw_value(
    make_app,
    log_output: io.StringIO,
    kind: str,
    value: str,  # type: ignore[no-untyped-def]
) -> None:
    app = make_app()

    @app.get("/brokers/credit/{tax_id}")
    @app.get("/brokers/accreditation/{npi}")
    @app.get("/brokers/dea/{license_number}")
    async def lookup(tax_id: str = "", npi: str = "", license_number: str = "") -> dict[str, str]:
        get_logger("t").info("broker_lookup_done")
        return {"ok": "1"}

    @app.get("/customer/{customer_id}")
    async def customer(customer_id: str) -> dict[str, str]:
        get_logger("t").info("customer_read")
        return {"ok": "1"}

    client = TestClient(app, raise_server_exceptions=False)
    assert client.get(f"/brokers/{kind}/{value}").status_code == 200
    assert client.get("/customer/cust-patel-ophthalmology").status_code == 200
    # What uvicorn's access logger would write for the same request.
    get_logger("uvicorn.access").info(f'127.0.0.1:1 - "GET /brokers/{kind}/{value} HTTP/1.1" 200')

    assert value not in log_output.getvalue()
    lines = json_lines(log_output)
    paths = {str(field(line, "path")) for line in lines if line.get("event") == "request_completed"}
    assert f"/brokers/{kind}/{REDACTED}" in paths
    assert "/customer/cust-patel-ophthalmology" in paths  # an ordinary path is not mangled


@pytest.mark.parametrize(("kind", "value"), LOOKUPS)
async def test_the_access_denied_line_of_a_refused_lookup_carries_no_raw_value(
    make_app,
    log_output: io.StringIO,
    kind: str,
    value: str,  # type: ignore[no-untyped-def]
) -> None:
    from authz_core.declarations import requires
    from authz_core.interceptor import Interceptor
    from authz_core.types import Caller
    from fastapi import Depends, FastAPI
    from mckesson_logging import CorrelationMiddleware

    class _Resolver:
        async def resolve(self, request, *, trusted_only: bool) -> Caller:  # type: ignore[no-untyped-def]
            return Caller(
                user_uid=uuid.uuid4(),
                user_type="external",
                tenant_uids=frozenset(),
                session_uid=uuid.uuid4(),
                idp_user_id="00uTEST",
                trusted_service=False,
            )

    class _NoCodes:
        async def codes_for(self, caller: Caller) -> frozenset[str] | None:
            return frozenset()

    app = FastAPI(dependencies=[Depends(Interceptor(_Resolver(), _NoCodes()))])
    app.add_middleware(CorrelationMiddleware)

    @app.get("/brokers/credit/{tax_id}")
    @app.get("/brokers/accreditation/{npi}")
    @app.get("/brokers/dea/{license_number}")
    @requires("broker.lookup")
    async def lookup(tax_id: str = "", npi: str = "", license_number: str = "") -> dict[str, str]:
        return {"ok": "1"}

    client = TestClient(app, raise_server_exceptions=False)
    assert client.get(f"/brokers/{kind}/{value}").status_code == 403
    denied = [x for x in json_lines(log_output) if x.get("event") == "access_denied"]
    assert len(denied) == 1 and field(denied[0], "reason") == "missing_permission"
    assert value not in log_output.getvalue()
