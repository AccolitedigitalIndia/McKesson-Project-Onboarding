"""The exchange archive gets a masked copy of every Okta request and response."""

from __future__ import annotations

import json
from typing import Any

import httpx
import structlog
from okta_client.redaction import MASK, UNPARSEABLE_URL, mask_headers, mask_json, mask_url
from okta_client.retry import RetryPolicy
from okta_client.users_api import OktaError, OktaUsersApiClient

TOKEN = "SSWS-ADMIN-TOKEN"


class ListSink:
    def __init__(self) -> None:
        self.records: list[dict[str, Any]] = []

    def submit(self, record: dict[str, Any]) -> None:
        self.records.append(record)


class RaisingSink:
    def submit(self, record: dict[str, Any]) -> None:
        raise RuntimeError("storage is down")


def make_client(handle: Any, sink: Any) -> OktaUsersApiClient:
    http = httpx.AsyncClient(
        base_url="https://okta.test",
        headers={"Authorization": f"SSWS {TOKEN}"},
        transport=httpx.MockTransport(handle),
    )
    # No retries: these tests are about what one exchange looks like in the archive.
    return OktaUsersApiClient(http, exchange_sink=sink, retry=RetryPolicy(max_retries=0))


def test_masking_covers_the_known_secret_fields() -> None:
    assert mask_headers({"Authorization": "SSWS x", "Set-Cookie": "sid=1", "Accept": "a"}) == {
        "Authorization": MASK,
        "Set-Cookie": MASK,
        "Accept": "a",
    }
    masked = mask_json(
        {
            "activationToken": "t",
            "activationUrl": "u",
            "credentials": {"password": {"value": "p"}, "recovery_question": {"answer": "a"}},
            "profile": {"email": "a@b.com"},
        }
    )
    assert masked["activationToken"] == MASK
    assert masked["activationUrl"] == MASK
    assert masked["credentials"]["password"] == MASK
    assert masked["credentials"]["recovery_question"]["answer"] == MASK
    assert masked["profile"] == {"email": MASK}  # personal data is masked too


async def test_request_and_response_are_archived_without_secrets() -> None:
    def handle(_: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={"id": "00u1", "activationToken": "SECRET-ACTIVATION", "status": "STAGED"},
            headers={"Set-Cookie": "sid=SECRET-COOKIE", "x-okta-request-id": "req-1"},
        )

    sink = ListSink()
    structlog.contextvars.bind_contextvars(request_id="rid-123")
    try:
        await make_client(handle, sink).create_staged_user(
            email="a@b.com", first_name="A", last_name="B"
        )
    finally:
        structlog.contextvars.clear_contextvars()

    (record,) = sink.records
    assert record["request_id"] == "rid-123"
    assert record["request"]["method"] == "POST"
    assert record["request"]["url"] == "https://okta.test/api/v1/users?activate=false"
    assert record["request"]["body"]["profile"]["email"] == MASK
    assert "a@b.com" not in json.dumps(record)
    assert record["request"]["headers"]["authorization"] == MASK
    assert record["response"]["status_code"] == 200
    assert record["response"]["body"]["id"] == "00u1"
    assert record["response"]["body"]["activationToken"] == MASK
    assert record["response"]["headers"]["x-okta-request-id"] == "req-1"
    text = json.dumps(record)
    for secret in (TOKEN, "SECRET-ACTIVATION", "SECRET-COOKIE"):
        assert secret not in text


async def test_an_okta_error_response_is_archived_too() -> None:
    def handle(_: httpx.Request) -> httpx.Response:
        return httpx.Response(403, json={"errorCode": "E0000006", "errorSummary": "denied"})

    sink = ListSink()
    try:
        await make_client(handle, sink).activate_and_send_email("00u1")
    except OktaError:
        pass
    (record,) = sink.records
    assert record["response"]["status_code"] == 403
    assert record["response"]["body"]["errorCode"] == "E0000006"


async def test_an_unreachable_okta_is_archived_with_the_request_only() -> None:
    def handle(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused", request=request)

    sink = ListSink()
    try:
        await make_client(handle, sink).get_user("a@b.com")
    except OktaError:
        pass
    (record,) = sink.records
    assert record["response"] is None
    assert record["failure"] == "ConnectError"
    assert record["request"]["method"] == "GET"


async def test_non_json_and_oversized_bodies_are_not_stored() -> None:
    def handle(_: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=b"<html>not json</html>")

    sink = ListSink()
    try:
        await make_client(handle, sink).get_user("a@b.com")
    except Exception:  # noqa: BLE001 - the client expects JSON; only the archive matters here
        pass
    (record,) = sink.records
    assert "not json" not in json.dumps(record)
    assert record["response"]["body"].startswith("(non-JSON body")


async def test_a_failing_sink_never_breaks_the_okta_call() -> None:
    def handle(_: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"id": "00u1"})

    user_id = await make_client(handle, RaisingSink()).create_staged_user(
        email="a@b.com", first_name="A", last_name="B"
    )
    assert user_id == "00u1"


OKTA_ID = "00u1abcdefghijklmnop"


def test_mask_url_hides_a_login_in_the_path() -> None:
    masked = mask_url("https://x.okta.com/api/v1/users/a.b%40clinic.com")
    assert masked == "https://x.okta.com/api/v1/users/{login}"
    assert "@" not in masked and "clinic.com" not in masked
    raw = mask_url("https://x.okta.com/api/v1/users/a.b@clinic.com/lifecycle/activate")
    assert raw == "https://x.okta.com/api/v1/users/{login}/lifecycle/activate"
    # A short username is a login too, and so is a double-encoded email.
    assert mask_url("https://x.okta.com/api/v1/users/amit.patel") == (
        "https://x.okta.com/api/v1/users/{login}"
    )
    assert mask_url("https://x.okta.com/api/v1/users/a%2540b.com").endswith("/users/{login}")
    # An Okta id is not personal data and stays, so the record still says who it was about.
    ident = f"https://x.okta.com/api/v1/users/{OKTA_ID}/lifecycle/activate?sendEmail=true"
    assert mask_url(ident) == ident
    assert mask_url("https://x.okta.com/api/v1/users/me") == "https://x.okta.com/api/v1/users/me"


def test_mask_url_keeps_only_known_safe_query_values() -> None:
    url = "https://x.okta.com/api/v1/users?sendEmail=true&token=T0&search=a%40b.com&q=Amit&limit=5"
    masked = mask_url(url)
    assert masked == (
        "https://x.okta.com/api/v1/users?sendEmail=true&token=***&search=***&q=***&limit=5"
    )
    assert mask_url("https://x.okta.com/api/v1/users?a@b.com&activate=false") == (
        "https://x.okta.com/api/v1/users?***&activate=false"
    )


def test_mask_url_keeps_an_ipv6_host() -> None:
    masked = mask_url("http://[::1]:8080/api/v1/users/a%40b.com")
    assert masked == "http://[::1]:8080/api/v1/users/{login}"


def test_mask_url_never_stores_input_it_cannot_parse() -> None:
    assert mask_url("http://[bad") == UNPARSEABLE_URL
    assert mask_url("") == ""
    assert mask_url("not a url") == "not a url"


def test_location_and_link_headers_are_masked_like_urls() -> None:
    masked = mask_headers(
        {
            "Location": "https://x.okta.com/api/v1/users/a%40b.com?x=1",
            "Link": '<https://x.okta.com/api/v1/users?search=a%40b.com&after=9>; rel="next"',
            "Accept": "application/json",
        }
    )
    assert masked["Location"] == "https://x.okta.com/api/v1/users/{login}?x=***"
    assert masked["Link"] == '<https://x.okta.com/api/v1/users?search=***&after=9>; rel="next"'
    assert masked["Accept"] == "application/json"


async def test_an_archived_lookup_url_has_no_email() -> None:
    def handle(_: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"id": "00u1", "status": "ACTIVE"})

    sink = ListSink()
    await make_client(handle, sink).get_user("dr.patel@clinic-e2e.com")
    (record,) = sink.records
    assert record["request"]["url"] == "https://okta.test/api/v1/users/{login}"
    assert "clinic-e2e" not in json.dumps(record["request"])
