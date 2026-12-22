"""The invitation service client: what it sends, and how each answer is turned into a result."""

from __future__ import annotations

import json
import uuid
from collections.abc import Callable

import httpx
import pytest
from structlog.testing import capture_logs

from app.invitation_client import InvitationClient, InvitationServiceError

TENANT = uuid.UUID("11111111-1111-1111-1111-111111111111")
EMAIL = "dr.patel@example.com"


def client_for(handler: Callable[[httpx.Request], httpx.Response]) -> InvitationClient:
    return InvitationClient(
        "http://invitations.test/",
        "secret-key-0123456789",
        timeout_seconds=5,
        transport=httpx.MockTransport(handler),
    )


async def invite(client: InvitationClient) -> bool:
    result = await client.invite(email=EMAIL, tenant_uid=TENANT, idempotency_key="row-1")
    return result.had_account


async def test_it_sends_the_request_the_service_expects() -> None:
    seen: dict[str, httpx.Request] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["request"] = request
        return httpx.Response(
            202, json={"status": "accepted"}, headers={"X-Address-Had-Account": "false"}
        )

    assert await invite(client_for(handler)) is False
    request = seen["request"]
    assert request.method == "POST" and request.url.path == "/invitationService"
    assert request.headers["x-api-key"] == "secret-key-0123456789"
    assert request.headers["idempotency-key"] == "row-1", "the row's key goes with the call"
    assert json.loads(request.content) == {
        "email": EMAIL,
        "tenant_uid": str(TENANT),
        "is_primary": True,
    }


async def test_a_new_person_is_invited() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(202, json={}, headers={"x-address-had-account": "false"})

    assert await invite(client_for(handler)) is False


async def test_an_address_that_had_an_account_is_reported_not_invited() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(202, json={}, headers={"x-address-had-account": "true"})

    assert await invite(client_for(handler)) is True


async def test_a_missing_header_counts_as_a_new_person() -> None:
    assert await invite(client_for(lambda r: httpx.Response(202, json={}))) is False


@pytest.mark.parametrize(
    ("status", "detail", "code", "retryable"),
    [
        (503, {"code": "okta_rate_limited", "retryable": True}, "okta_rate_limited", True),
        (502, {"code": "okta_unavailable", "retryable": True}, "okta_unavailable", True),
        (502, {"code": "okta_misconfigured", "retryable": False}, "okta_misconfigured", False),
        (
            503,
            {"code": "okta_user_limit_reached", "retryable": False},
            "okta_user_limit_reached",
            False,
        ),
        (
            422,
            {"code": "okta_validation_failed", "retryable": False},
            "okta_validation_failed",
            False,
        ),
        (422, "tenant is not an active customer tenant", "http_422", False),
        (409, {"code": "already_member", "message": "x"}, "already_member", False),
        (502, "User service failed (retry)", "http_502", True),
        (500, None, "http_500", True),
        (404, None, "http_404", False),
    ],
)
async def test_an_error_says_whether_trying_again_can_help(
    status: int, detail: object, code: str, retryable: bool
) -> None:
    body = {"detail": detail} if detail is not None else {}
    client = client_for(lambda r: httpx.Response(status, json=body))
    with pytest.raises(InvitationServiceError) as caught:
        await invite(client)
    assert (caught.value.code, caught.value.retryable, caught.value.status_code) == (
        code,
        retryable,
        status,
    )


async def test_already_member_is_logged_skipped_and_other_permanent_failures_as_errors() -> None:
    """A 409 already_member is a success when the sender repeats its first call: no ERROR alert."""
    seen: dict[str, dict[str, object]] = {}
    for status, detail in ((409, {"code": "already_member"}), (422, "bad tenant")):
        client = client_for(lambda r, s=status, d=detail: httpx.Response(s, json={"detail": d}))
        with capture_logs() as logs, pytest.raises(InvitationServiceError):
            await invite(client)
        [line] = [e for e in logs if e["event"] == "invitation_service_called"]
        seen[str(status)] = line
    member, refused = seen["409"], seen["422"]
    assert (member["log_level"], member["outcome"], member["result"]) == (
        "warning",
        "skipped",
        "already_member",
    )
    assert (refused["log_level"], refused["outcome"], refused["result"]) == (
        "error",
        "failure",
        "failed",
    )


@pytest.mark.parametrize("status", [401, 403])
async def test_a_refused_key_is_not_retryable(status: int) -> None:
    client = client_for(lambda r: httpx.Response(status, json={"detail": "nope"}))
    with pytest.raises(InvitationServiceError) as caught:
        await invite(client)
    assert caught.value.code == "not_authorised" and caught.value.retryable is False


async def test_a_body_that_is_not_json_is_still_an_error() -> None:
    client = client_for(lambda r: httpx.Response(502, text="<html>bad gateway</html>"))
    with pytest.raises(InvitationServiceError) as caught:
        await invite(client)
    assert caught.value.code == "http_502" and caught.value.retryable is True


async def test_a_code_that_is_not_a_plain_word_is_not_copied() -> None:
    detail = {"code": "bad code with <markup> and dr.patel@example.com", "retryable": False}
    client = client_for(lambda r: httpx.Response(422, json={"detail": detail}))
    with pytest.raises(InvitationServiceError) as caught:
        await invite(client)
    assert caught.value.code == "http_422"


async def test_a_timeout_and_an_unreachable_service_can_be_retried() -> None:
    def times_out(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("slow", request=request)

    def refuses(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("down", request=request)

    for handler, code in ((times_out, "timeout"), (refuses, "unreachable")):
        with pytest.raises(InvitationServiceError) as caught:
            await invite(client_for(handler))
        assert (caught.value.code, caught.value.retryable) == (code, True)


async def test_no_error_carries_the_email_or_the_key() -> None:
    client = client_for(
        lambda r: httpx.Response(
            422, json={"detail": f"{EMAIL} refused, key secret-key-0123456789"}
        )
    )
    with pytest.raises(InvitationServiceError) as caught:
        await invite(client)
    shown = f"{caught.value!s} {caught.value!r} {caught.value.code}"
    assert EMAIL not in shown and "secret-key" not in shown


async def test_a_resend_posts_only_the_email_to_the_resend_route() -> None:
    seen: dict[str, httpx.Request] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["request"] = request
        return httpx.Response(200, json={"uid": "u", "status": "invited"})

    client = client_for(handler)
    result = await client.resend(email=EMAIL, tenant_uid=TENANT, idempotency_key="row-2")

    assert result.had_account is False, "a resend always sends an email"
    request = seen["request"]
    assert request.url.path == "/invitationService/resend"
    assert json.loads(request.content) == {"email": EMAIL}
    assert request.headers["x-api-key"] == "secret-key-0123456789"
    assert request.headers["idempotency-key"] == "row-2"


async def test_a_resend_answered_202_is_not_a_success() -> None:
    """The resend route answers 200; anything else is read as an error, not as 'sent'."""
    client = client_for(lambda r: httpx.Response(202, json={}))
    with pytest.raises(InvitationServiceError):
        await client.resend(email=EMAIL, tenant_uid=TENANT, idempotency_key="row-2")


@pytest.mark.parametrize(
    ("status", "detail", "code", "retryable"),
    [
        (404, "No pending invitation", "http_404", False),
        (409, {"code": "already_active", "message": "x", "login": True}, "already_active", False),
        (503, {"code": "okta_rate_limited", "retryable": True}, "okta_rate_limited", True),
    ],
)
async def test_a_resend_error_says_whether_trying_again_can_help(
    status: int, detail: object, code: str, retryable: bool
) -> None:
    client = client_for(lambda r: httpx.Response(status, json={"detail": detail}))
    with pytest.raises(InvitationServiceError) as caught:
        await client.resend(email=EMAIL, tenant_uid=TENANT, idempotency_key="row-2")
    assert (caught.value.code, caught.value.retryable) == (code, retryable)


async def test_the_names_go_in_the_body_of_both_calls_and_only_when_there_are_any() -> None:
    bodies: list[dict[str, object]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        bodies.append(json.loads(request.content))
        return httpx.Response(
            200 if request.url.path.endswith("/resend") else 202,
            json={"uid": "u", "status": "invited"},
            headers={"x-address-had-account": "false"},
        )

    client = client_for(handler)
    await client.invite(
        email=EMAIL, tenant_uid=TENANT, idempotency_key="k1", first_name="Amit", last_name="Patel"
    )
    await client.invite(email=EMAIL, tenant_uid=TENANT, idempotency_key="k2")
    await client.resend(
        email=EMAIL, tenant_uid=TENANT, idempotency_key="k3", first_name="Amit", last_name="Patel"
    )
    await client.resend(email=EMAIL, tenant_uid=TENANT, idempotency_key="k4", last_name="Patel")

    invited_with, invited_without, resent_with, resent_last_only = bodies
    assert (invited_with["first_name"], invited_with["last_name"]) == ("Amit", "Patel")
    assert "first_name" not in invited_without and "last_name" not in invited_without
    assert (resent_with["first_name"], resent_with["last_name"]) == ("Amit", "Patel")
    assert resent_last_only == {"email": EMAIL, "last_name": "Patel"}
