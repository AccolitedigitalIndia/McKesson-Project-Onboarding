"""The two simulated requests: accepted, and no event of their own."""

from __future__ import annotations

import uuid

from app.adapters.base import AdapterContext
from app.adapters.factory import default_adapters
from app.adapters.requests import (
    CompleteAccount,
    RequestAccountNumber,
    SendCustomerSuccessSetup,
    SendDeclarations,
    SendPrefilledForm,
    SendTechnologySetup,
)
from app.clients import ServiceClients


def _ctx() -> AdapterContext:
    return AdapterContext(uuid.uuid4(), "OPP_1", uuid.uuid4())


async def test_each_request_is_accepted_and_raises_no_event_of_its_own() -> None:
    adapters = default_adapters("simulated", ServiceClients.unconnected())
    for key, kind in (
        ("salesforce.request_account_number", RequestAccountNumber),
        ("salesforce.complete_account", CompleteAccount),
        ("docusign.send_prefilled_form", SendPrefilledForm),
        ("docusign.send_declarations", SendDeclarations),
    ):
        op = adapters.create(key, {})
        assert isinstance(op, kind)
        assert op.response_event is None
        assert (await op.call(_ctx())).outcome == "found"


def test_the_requests_are_not_there_when_adapters_are_off() -> None:
    off = default_adapters("off", ServiceClients.unconnected())
    assert "salesforce.request_account_number" not in off.operations


async def test_the_technology_and_customer_success_sends_answer_with_their_own_event() -> None:
    adapters = default_adapters("simulated", ServiceClients.unconnected())
    for key, kind, event in (
        ("technology.send_setup_info", SendTechnologySetup, "adapters.technology.sent"),
        (
            "customer_success.send_setup_info",
            SendCustomerSuccessSetup,
            "adapters.customer_success.sent",
        ),
    ):
        op = adapters.create(key, {})
        assert isinstance(op, kind)
        assert op.response_event == event
        assert (await op.call(_ctx())).outcome == "sent"
