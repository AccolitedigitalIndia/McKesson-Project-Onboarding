"""Which actions involve a mock, for the Workflow Test Console to highlight."""

from __future__ import annotations

import re
from pathlib import Path
from types import SimpleNamespace

import pytest
from workflow_engine.snapshot.models import Action

from app.adapters.factory import default_adapters
from app.adapters.onboarding import ENTITY_OPERATIONS
from app.clients import ServiceClients
from app.mocks import SENDER_MOCKS, STAND_IN_TASKS, mock_reason, set_live, step_mocks

SEED = Path(__file__).resolve().parents[1] / "itests" / "db" / "v2" / "100_workflow_v2.sql"


@pytest.mark.parametrize(
    "key",
    [
        "lexisnexis.lookup",
        "hibcc.lookup",
        "hibcc.request_hin",
        "npi.lookup",
        "document_ai.validate_document",
        "value_sources.check_value",
        "salesforce.request_account_number",
        "salesforce.complete_account",
        "technology.send_setup_info",
        "customer_success.send_setup_info",
        "docusign.send_prefilled_form",
        "docusign.send_declarations",
        "docusign.check_signature",
    ],
)
def test_a_simulated_adapter_operation_is_a_mock(key: str) -> None:
    assert "simulated" in (mock_reason("call_adapter", key) or "")


def test_the_operations_that_write_real_records_are_not_mocks() -> None:
    for operation in ENTITY_OPERATIONS:
        assert mock_reason("call_adapter", operation.key) is None, operation.key


def test_an_operation_the_app_calls_for_real_is_not_a_mock() -> None:
    assert mock_reason("call_adapter", "npi.lookup") is not None
    set_live(frozenset({"npi.lookup"}))
    try:
        assert mock_reason("call_adapter", "npi.lookup") is None
        assert mock_reason("call_adapter", "hibcc.lookup") is not None, "only the live one"
    finally:
        set_live(frozenset())


def test_an_operation_with_no_adapter_yet_is_said_to_have_none() -> None:
    assert (
        default_adapters("simulated", ServiceClients.unconnected()).is_mock(
            "okta.create_user_and_invite"
        )
        is None
    )
    assert "no adapter yet" in (mock_reason("call_adapter", "okta.create_user_and_invite") or "")


def test_a_new_operation_is_a_mock_until_it_says_otherwise() -> None:
    from app.adapters.base import AdapterOperation

    assert AdapterOperation.mock is True


@pytest.mark.parametrize("action_type", sorted(SENDER_MOCKS))
def test_a_mock_sender_is_a_mock(action_type: str) -> None:
    assert mock_reason(action_type, None)


def test_a_task_people_really_do_is_not_a_mock_and_a_stand_in_task_is() -> None:
    assert mock_reason("create_task", "Launch the onboarding") is None
    assert mock_reason("create_task", "Approve the primary contact") is None
    assert mock_reason("create_task", "Record the credit decision") is None
    # no stand-in task is left in flow v2.3: a title is one only while STAND_IN_TASKS names it
    assert mock_reason("create_task", "Create the shell account (stub values) in SAP") is None
    with pytest.MonkeyPatch.context() as m:
        m.setitem(STAND_IN_TASKS, "A stand-in", "stands in for an outside work item")
        assert "stands in for" in (mock_reason("create_task", "A stand-in") or "")


def test_every_stand_in_task_is_a_task_the_seed_really_creates() -> None:
    """A task renamed in the seed would stop being highlighted without anyone noticing."""
    titles = set(re.findall(r'"title": "([^"]+)"', SEED.read_text(encoding="utf-8")))
    assert set(STAND_IN_TASKS) <= titles, sorted(set(STAND_IN_TASKS) - titles)


def action(kind: str, **fields: object) -> Action:
    base: dict[str, object] = {
        "position": 1,
        "fires_when": "on_start",
        "action_type": kind,
        "params": {},
    }
    return Action.model_validate({**base, **fields})


def test_a_step_lists_what_in_its_configured_actions_involves_a_mock_once_each() -> None:
    step = SimpleNamespace(
        name="Account number request",
        actions=[
            action("call_adapter", adapter_operation="salesforce.request_account_number"),
            action("create_task", queue="sales_ops", params={"title": "Launch the onboarding"}),
            action("call_adapter", adapter_operation="technology.send_setup_info"),
            action("call_adapter", adapter_operation="salesforce.request_account_number"),
        ],
    )
    found = step_mocks(step)
    assert len(found) == 2
    assert found[0].startswith("salesforce.request_account_number: ")
    assert found[1].startswith("technology.send_setup_info: ")


def test_a_step_with_only_real_actions_has_no_mocks() -> None:
    step = SimpleNamespace(
        name="Onboarding started",
        actions=[action("call_adapter", adapter_operation="onboard.create_user")],
    )
    assert step_mocks(step) == []
