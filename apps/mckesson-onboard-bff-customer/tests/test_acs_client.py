"""Unit tests for app.email.acs_client.

Exercises the non-deliverable filter and the SDK-call shape via an
injected fake EmailClient — the real azure.communication.email SDK is
never imported during these tests.
"""

from __future__ import annotations

from typing import Any
from unittest.mock import MagicMock

import pytest
from app.email import acs_client

# Test recipient that has to bypass the RFC 2606 non-deliverable filter
# so the "happy path" send tests can reach the (mocked) SDK call. A
# truly reserved address (.example/.invalid/.test/.localhost or
# example.com/.net/.org) would short-circuit before begin_send. Domain
# below is RFC-shape-valid, not RFC 2606 reserved, and not a real
# person's mailbox — picked for the privacy concern flagged in review.
_DELIVERABLE_FIXTURE = "qa-recipient@deliverable-fixture.bounteous-test"


@pytest.fixture(autouse=True)
def _reset_singleton() -> Any:
    """Reset the lazy EmailClient singleton between tests."""
    acs_client._client = None
    yield
    acs_client._client = None


# --- _is_non_deliverable -----------------------------------------------------


@pytest.mark.parametrize(
    "address",
    [
        "user@host.example",
        "USER@HOST.EXAMPLE",
        "user@host.invalid",
        "user@host.localhost",
        "user@host.test",
        "user@deep.sub.example",
    ],
)
def test_is_non_deliverable_reserved_tlds(address: str) -> None:
    assert acs_client._is_non_deliverable(address) is True


@pytest.mark.parametrize(
    "address",
    ["user@example.com", "USER@EXAMPLE.NET", "user@example.org"],
)
def test_is_non_deliverable_reserved_domains(address: str) -> None:
    assert acs_client._is_non_deliverable(address) is True


@pytest.mark.parametrize(
    "address",
    [
        "qa-recipient@deliverable-fixture.com",
        "someone@gmail.com",
        # Substring trap: domain contains "example." but is not a reserved TLD.
        "x@aexample.net",
        # Substring trap: ends in "example" but no leading dot.
        "x@notexample",
    ],
)
def test_is_non_deliverable_deliverable_addresses(address: str) -> None:
    assert acs_client._is_non_deliverable(address) is False


def test_is_non_deliverable_handles_malformed_address() -> None:
    # No @ — treat as deliverable so a real send attempt produces the
    # honest failure, rather than silently swallowing the recipient.
    assert acs_client._is_non_deliverable("not-an-email") is False


# --- send_invite_email -------------------------------------------------------


def test_send_invite_email_skips_non_deliverable_without_acs_call(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Inject a fake client that explodes if touched — proves the filter
    # short-circuits before the SDK is invoked.
    boom = MagicMock()
    boom.begin_send.side_effect = AssertionError("ACS must not be called")
    acs_client._client = boom
    monkeypatch.setenv("ACS_SENDER_ADDRESS", "sender@azurecomm.example")

    status = acs_client.send_invite_email(
        recipient="dr.patel@patelretina.example",
        subject="Subject",
        body="Body",
        link_url="http://localhost:5173/onboarding/welcome?customerId=x",
    )

    assert status == "skipped_non_deliverable"
    boom.begin_send.assert_not_called()


def test_send_invite_email_returns_failed_on_sdk_exception(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fake = MagicMock()
    fake.begin_send.side_effect = RuntimeError("HTTP 500 from ACS")
    acs_client._client = fake
    monkeypatch.setenv("ACS_SENDER_ADDRESS", "sender@azurecomm.example")

    status = acs_client.send_invite_email(
        recipient=_DELIVERABLE_FIXTURE,
        subject="Subject",
        body="Body",
        link_url="http://localhost:5173/onboarding/welcome?customerId=x",
    )

    assert status == "failed"


def test_send_invite_email_returns_failed_when_unsucceeded(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Poller settles in a non-Succeeded terminal state (e.g. "Failed",
    # "Canceled"). Treat as a send failure.
    fake = MagicMock()
    fake.begin_send.return_value.result.return_value = MagicMock(status="Failed")
    acs_client._client = fake
    monkeypatch.setenv("ACS_SENDER_ADDRESS", "sender@azurecomm.example")

    status = acs_client.send_invite_email(
        recipient=_DELIVERABLE_FIXTURE,
        subject="Subject",
        body="Body",
        link_url="http://localhost:5173/onboarding/welcome?customerId=x",
    )

    assert status == "failed"


def test_send_invite_email_returns_failed_when_env_unset(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # No ACS_SENDER_ADDRESS, no cached client, no connection string ->
    # config-missing path returns "failed" without calling the SDK.
    monkeypatch.delenv("ACS_SENDER_ADDRESS", raising=False)
    monkeypatch.delenv("ACS_CONNECTION_STRING", raising=False)

    status = acs_client.send_invite_email(
        recipient=_DELIVERABLE_FIXTURE,
        subject="Subject",
        body="Body",
        link_url="http://localhost:5173/onboarding/welcome?customerId=x",
    )

    assert status == "failed"


def test_send_invite_email_appends_link_and_returns_sent(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fake = MagicMock()
    fake.begin_send.return_value.result.return_value = MagicMock(status="Succeeded")
    acs_client._client = fake
    monkeypatch.setenv("ACS_SENDER_ADDRESS", "sender@azurecomm.example")

    status = acs_client.send_invite_email(
        recipient=_DELIVERABLE_FIXTURE,
        subject="Welcome",
        body="Hello there",
        link_url="http://localhost:5173/onboarding/welcome?customerId=cust-x",
    )

    assert status == "sent"
    fake.begin_send.assert_called_once()
    (message,), _ = fake.begin_send.call_args
    # senderAddress must be a bare email — ACS rejects the RFC 5322
    # mailbox form with a body-validation error.
    assert message["senderAddress"] == "sender@azurecomm.example"
    assert message["recipients"]["to"] == [{"address": _DELIVERABLE_FIXTURE}]
    assert message["content"]["subject"] == "Welcome"
    assert message["content"]["plainText"].endswith(
        "\n\nOnboarding link: http://localhost:5173/onboarding/welcome?customerId=cust-x"
    )
    # Original body is preserved, just with the link appended.
    assert message["content"]["plainText"].startswith("Hello there")
