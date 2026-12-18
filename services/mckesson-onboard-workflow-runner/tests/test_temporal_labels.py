"""What names a case's workflow in the Temporal UI: labels, search attributes, the fallback."""

from __future__ import annotations

import re
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from temporalio.service import RPCError, RPCStatusCode

from app.config import Settings
from app.temporal import client as temporal_client
from app.temporal.client import memo, search_attributes, wake_case
from app.temporal.models import CASE_STATUS_ATTRIBUTE, SEARCH_ATTRIBUTES, CaseLabels

LABELS = CaseLabels(
    case_id="9f2c",
    customer_name="Patel Ophthalmology",
    tenant_code="PATEL",
    opportunity_id="OPP-1",
    customer_type="independent_pharmacy",
    workflow_version=2,
    status="active",
)


def _settings() -> Settings:
    return Settings(database_url="postgresql://x@localhost/db", temporal_task_queue="q-test")


class _Client:
    def __init__(self, fail_first_with: RPCStatusCode | None = None) -> None:
        self.calls: list[dict[str, Any]] = []
        self._fail = fail_first_with

    async def start_workflow(self, *args: Any, **kwargs: Any) -> Any:
        self.calls.append(kwargs)
        if self._fail is not None and len(self.calls) == 1:
            raise RPCError("search attribute CustomerName is not defined", self._fail, b"")
        return SimpleNamespace(id=kwargs["id"])


def test_the_search_attributes_carry_every_label() -> None:
    names = {pair.key.name: pair.value for pair in search_attributes(LABELS)}
    assert names == {
        "CaseId": "9f2c",
        "CustomerName": "Patel Ophthalmology",
        "TenantCode": "PATEL",
        "OpportunityId": "OPP-1",
        "CustomerType": "independent_pharmacy",
        "WorkflowVersion": 2,
        "CaseStatus": "active",
    }


def test_the_memo_carries_the_labels_but_not_the_status() -> None:
    assert memo(LABELS)["customer_name"] == "Patel Ophthalmology"
    assert "status" not in memo(LABELS)  # it changes: the search attribute follows it


def test_the_registered_list_matches_what_the_code_sets() -> None:
    in_code = {
        (pair.key.name, pair.key.indexed_value_type.name.title())
        for pair in search_attributes(LABELS)
    }
    assert in_code == set(SEARCH_ATTRIBUTES)  # names and types
    assert CASE_STATUS_ATTRIBUTE in {n for n, _ in SEARCH_ATTRIBUTES}


def test_the_pipeline_registers_exactly_the_declared_attributes() -> None:
    script = (Path(__file__).resolve().parents[3] / "infra/devops/scripts/releases.sh").read_text()
    line = re.search(r'search_attributes="([^"]+)"', script)
    assert line is not None
    assert set(line.group(1).split()) == {f"{n}:{t}" for n, t in SEARCH_ATTRIBUTES}


async def test_a_start_with_labels_carries_memo_and_search_attributes() -> None:
    client = _Client()
    await wake_case(client, _settings(), "9f2c", LABELS)  # type: ignore[arg-type]
    (call,) = client.calls
    assert call["memo"]["opportunity_id"] == "OPP-1"
    assert call["search_attributes"] is not None


async def test_a_start_without_labels_is_as_before() -> None:
    client = _Client()
    await wake_case(client, _settings(), "9f2c")  # type: ignore[arg-type]
    (call,) = client.calls
    assert call["memo"] is None and call["search_attributes"] is None


async def test_unregistered_search_attributes_do_not_stop_the_case() -> None:
    client = _Client(fail_first_with=RPCStatusCode.INVALID_ARGUMENT)
    handle = await wake_case(client, _settings(), "9f2c", LABELS)  # type: ignore[arg-type]
    first, second = client.calls
    assert first["search_attributes"] is not None
    assert second["search_attributes"] is None  # started again without them
    assert second["memo"] == first["memo"]  # the memo still names it
    assert handle.id == "case-9f2c"


async def test_any_other_start_failure_is_raised() -> None:
    client = _Client(fail_first_with=RPCStatusCode.UNAVAILABLE)
    with pytest.raises(RPCError):
        await wake_case(client, _settings(), "9f2c", LABELS)  # type: ignore[arg-type]
    assert len(client.calls) == 1


async def test_unreadable_labels_are_none_not_an_error() -> None:
    def broken() -> Any:
        raise RuntimeError("database away")

    assert await temporal_client.load_labels(broken, "9f2c") is None  # type: ignore[arg-type]
