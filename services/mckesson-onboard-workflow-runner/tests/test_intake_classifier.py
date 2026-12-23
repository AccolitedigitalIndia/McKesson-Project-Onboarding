"""The mock intake form data classifier (intake.classify)."""

import uuid

import pytest

from app.adapters.base import AdapterContext
from app.adapters.classifier import IntakeClassify
from app.adapters.factory import default_adapters
from app.clients import ServiceClients
from app.executor.base import PermanentFailure

CTX = AdapterContext(uuid.uuid4(), "TENANT", uuid.uuid4())


async def test_the_full_set_goes_to_five_teams_and_the_small_set_to_three() -> None:
    factory = default_adapters("simulated", ServiceClients.unconnected())
    full = await factory.create("intake.classify", {"document_set": "full"}).call(CTX)
    small = await factory.create("intake.classify", {"document_set": "small"}).call(CTX)
    assert full.outcome == small.outcome == "classified"
    assert len(full.data["groups"]) == 5 and len(small.data["groups"]) == 3


def test_it_answers_by_itself_so_it_raises_no_task_and_is_a_mock() -> None:
    operation = default_adapters("manual", ServiceClients.unconnected()).create(
        "intake.classify", {"document_set": "full"}
    )
    assert isinstance(operation, IntakeClassify)
    assert operation.human_task(CTX) is None and operation.mock is True
    assert operation.response_event == "adapters.intake.classified"
    assert operation.result_field == "intake_classification"


def test_it_needs_the_document_set() -> None:
    with pytest.raises(PermanentFailure, match="document_set"):
        default_adapters("simulated", ServiceClients.unconnected()).create("intake.classify", {})


async def test_the_two_team_set_of_flow_v2_2_goes_to_the_two_external_teams() -> None:
    factory = default_adapters("simulated", ServiceClients.unconnected())
    two = await factory.create("intake.classify", {"document_set": "two"}).call(CTX)
    assert two.outcome == "classified"
    assert set(two.data["groups"].values()) == {"Licensing and compliance", "Accounts payable"}
