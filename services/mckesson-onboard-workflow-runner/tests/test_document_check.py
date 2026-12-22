"""The simulated document check, and the status the check event sets."""

from __future__ import annotations

import uuid

import pytest

from app.adapters.base import AdapterContext
from app.adapters.documents import CHECK_EVENT, DocumentCheck, SimulatedDocumentClient
from app.adapters.factory import default_adapters
from app.clients import ServiceClients


def _ctx() -> AdapterContext:
    return AdapterContext(uuid.uuid4(), "OPP_1", uuid.uuid4())


@pytest.mark.parametrize(
    ("file_name", "outcome"),
    [
        ("w9.pdf", "passed"),
        ("bad_scan.pdf", "failed"),
        ("Blurry.png", "failed"),
        ("FAIL.pdf", "failed"),
    ],
)
async def test_the_simulation_passes_a_normal_file_and_fails_a_bad_one(
    file_name: str, outcome: str
) -> None:
    op = DocumentCheck(
        DocumentCheck.inputs_model(document_type="w_9", version=1, file_name=file_name),
        SimulatedDocumentClient(),
    )
    result = await op.call(_ctx())
    assert result.outcome == outcome
    assert op.response_event == CHECK_EVENT
    assert op.event_data() == {"document_type": "w_9"}


def test_the_factory_builds_it_from_the_inputs_the_controller_plans() -> None:
    made = default_adapters("simulated", ServiceClients.unconnected()).create(
        "document_ai.validate_document",
        {"document_type": "w_9", "version": 2, "file_name": "w9.pdf"},
    )
    assert isinstance(made, DocumentCheck)
