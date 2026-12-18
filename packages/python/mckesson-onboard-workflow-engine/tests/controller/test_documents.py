"""The documents a started step needs: ask once, check, review, and nothing when verified."""

from __future__ import annotations

from dataclasses import replace
from datetime import UTC, datetime
from typing import Any

import pytest

from tests.mini import mini
from workflow_engine import documents
from workflow_engine.controller import evaluate
from workflow_engine.rules import NoRules
from workflow_engine.snapshot.models import Snapshot
from workflow_engine.snapshot.parse import SnapshotError, parse_snapshot
from workflow_engine.state.models import DocumentState, OnboardingState, StepInstance

NOW = datetime(2026, 11, 30, 9, 0, tzinfo=UTC)


class RuleWithDocuments(NoRules):
    """A rule engine that asks for two documents."""

    def documents(self, rule_key: str, state: OnboardingState) -> tuple[str, ...]:
        return ("w_9", "bank_statement") if rule_key == "r1" else ()


def snap(**step_documents: list[dict[str, str]]) -> Snapshot:
    raw = mini()
    raw["document_types"] = ["w_9", "bank_statement", "credit_application"]
    raw["document_names"] = {"w_9": "W-9", "bank_statement": "Bank statement"}
    for step in raw["steps"]:
        step["documents"] = step_documents.get(step["code"], [])
    return parse_snapshot(raw)


def state(*started: str, **docs: DocumentState) -> OnboardingState:
    return OnboardingState(
        values={"email": "a@b.test"},
        events_seen=frozenset({"e.start"}),
        attributes={"opportunity_id": "006-1", "onboarding_id": "case-1"},
        step_instances={c: StepInstance("started") for c in started},
        documents=docs,
    )


def plan(s: Snapshot, st: OnboardingState, rules: NoRules | None = None) -> list[Any]:
    return documents.plan(s, st, rules or RuleWithDocuments(), list(st.step_instances))


def test_a_started_step_asks_for_each_document_it_needs_once() -> None:
    s = snap(S02=[{"type": "w_9"}], S03=[{"type": "w_9"}, {"type": "credit_application"}])
    asked = plan(s, state("S02", "S03"))
    assert [p.payload["context"]["Document type"] for p in asked] == ["w_9", "credit_application"]
    assert all(p.action_type == "create_task" and p.target == "primary" for p in asked)
    assert all(p.payload["user_type"] == "external" for p in asked)
    assert asked[0].payload["title"] == "Upload W-9"
    assert asked[0].payload["context"]["Needed by"] == "S02, S03"
    assert (
        "/documents/upload?onboarding_id=case-1&document_type=w_9"
        in asked[0].payload["context"]["Upload link"]
    )


def test_a_step_that_has_not_started_asks_for_nothing() -> None:
    assert plan(snap(S02=[{"type": "w_9"}]), state()) == []


def test_the_types_a_rule_gives_are_asked_for() -> None:
    asked = plan(snap(S02=[{"from_rule": "r1"}]), state("S02"))
    assert [p.payload["context"]["Document type"] for p in asked] == ["w_9", "bank_statement"]


def test_a_rule_that_gives_none_asks_for_none() -> None:
    assert plan(snap(S02=[{"from_rule": "r1"}]), state("S02"), NoRules()) == []


def test_asking_again_is_the_same_action_so_it_is_queued_once() -> None:
    s = snap(S02=[{"type": "w_9"}])
    first, second = plan(s, state("S02")), plan(s, state("S02"))
    assert [p.idempotency_key for p in first] == [p.idempotency_key for p in second]


@pytest.mark.parametrize(
    ("doc", "expected"),
    [
        (None, documents.MISSING),
        (
            DocumentState(scan_status="pending", validation_status="pending", version_no=1),
            documents.SCANNING,
        ),
        (
            DocumentState(scan_status="infected", validation_status="pending", version_no=1),
            documents.INFECTED,
        ),
        (
            DocumentState(scan_status="clean", validation_status="pending", version_no=1),
            documents.CHECKING,
        ),
        (
            DocumentState(scan_status="clean", validation_status="discrepancy", version_no=1),
            documents.FAILED,
        ),
        (
            DocumentState(scan_status="clean", validation_status="passed", version_no=1),
            documents.VERIFIED,
        ),
        (
            DocumentState(scan_status="clean", validation_status="resolved", version_no=1),
            documents.VERIFIED,
        ),
    ],
)
def test_the_stage_of_a_document(doc: DocumentState | None, expected: str) -> None:
    assert documents.stage(doc) == expected


def test_an_uploaded_document_waits_for_the_scan() -> None:
    doc = DocumentState(scan_status="pending", validation_status="pending", version_no=1)
    assert plan(snap(S02=[{"type": "w_9"}]), state("S02", w_9=doc)) == []


def test_a_clean_document_is_checked() -> None:
    doc = DocumentState(
        scan_status="clean", validation_status="pending", version_no=1, file_name="w9.pdf"
    )
    (check,) = plan(snap(S02=[{"type": "w_9"}]), state("S02", w_9=doc))
    assert (check.action_type, check.target) == ("call_adapter", "document_ai.validate_document")
    assert check.payload["inputs"] == {"document_type": "w_9", "version": 1, "file_name": "w9.pdf"}


def test_a_failed_check_is_a_task_for_a_person_that_resolves_it() -> None:
    doc = DocumentState(scan_status="clean", validation_status="discrepancy", version_no=2)
    (review,) = plan(snap(S02=[{"type": "w_9"}]), state("S02", w_9=doc))
    assert (review.action_type, review.target) == ("create_task", "onboarding.specialist")
    assert review.payload["on_complete"] == {
        "event": "document_ai.document.checked",
        "status": "resolved",
        "data": {"document_type": "w_9"},
    }


def test_an_infected_file_is_asked_for_again_as_a_new_version() -> None:
    doc = DocumentState(scan_status="infected", validation_status="pending", version_no=1)
    first = plan(snap(S02=[{"type": "w_9"}]), state("S02"))[0]
    again = plan(snap(S02=[{"type": "w_9"}]), state("S02", w_9=doc))[0]
    assert again.payload["context"]["Why"].startswith("The last file")
    assert again.idempotency_key != first.idempotency_key, "version 2 is a new request"


def test_a_verified_document_asks_for_nothing() -> None:
    doc = DocumentState(scan_status="clean", validation_status="passed", version_no=1)
    assert plan(snap(S02=[{"type": "w_9"}]), state("S02", w_9=doc)) == []


def test_the_controller_plans_them_with_the_step_actions() -> None:
    s = snap(S02=[{"type": "w_9"}])
    st = replace(
        state("S02"), step_instances={"S01": StepInstance("done"), "S02": StepInstance("started")}
    )
    decision = evaluate(s, st, NOW, NoRules())
    assert [p.target for p in decision.actions if p.idempotency_key.startswith("doc-request")] == [
        "primary"
    ]


@pytest.mark.parametrize(
    ("entry", "problem"),
    [
        ({"type": "nope"}, "no document type nope"),
        ({"from_rule": "nope"}, "no rule nope"),
        ({"type": "w_9", "from_rule": "r1"}, "not both"),
        ({}, "not both, not neither"),
    ],
)
def test_the_snapshot_refuses_a_document_that_does_not_exist(
    entry: dict[str, str], problem: str
) -> None:
    raw = mini()
    raw["document_types"] = ["w_9"]
    raw["steps"][1]["documents"] = [entry]
    with pytest.raises(SnapshotError) as caught:
        parse_snapshot(raw)
    assert any(problem in p for p in caught.value.problems)


def owned(s: Snapshot) -> Snapshot:
    return s.model_copy(update={"document_owners": {"w_9": "finance.credit"}})


@pytest.mark.parametrize("check", ["passed", "discrepancy"])
def test_an_owned_document_gets_a_decision_by_its_team_whatever_the_check_said(check: str) -> None:
    doc = DocumentState(
        scan_status="clean", validation_status=check, version_no=1, file_name="a.pdf"
    )
    (task,) = plan(owned(snap(S02=[{"type": "w_9"}])), state("S02", w_9=doc))
    assert (task.action_type, task.target) == ("create_task", "finance.credit")
    assert task.payload["title"] == "Validate W-9"
    assert [a["status"] for a in task.payload["answers"]] == ["valid", "not_valid"]
    assert task.payload["answers"][1]["requires_note"] is True
    assert task.payload["answers"][0]["event_status"] == "resolved"
    assert task.payload["answers"][1]["event_status"] == "rejected"
    assert task.idempotency_key.startswith("doc-decision:w_9:v1")


def test_an_owned_document_is_checked_first_and_a_valid_answer_verifies_it() -> None:
    s = owned(snap(S02=[{"type": "w_9"}]))
    pending = DocumentState(scan_status="clean", validation_status="pending", version_no=1)
    (check,) = plan(s, state("S02", w_9=pending))
    assert check.action_type == "call_adapter"
    resolved = DocumentState(scan_status="clean", validation_status="resolved", version_no=1)
    assert plan(s, state("S02", w_9=resolved)) == []


def test_a_not_valid_answer_asks_the_customer_for_a_new_version() -> None:
    s = owned(snap(S02=[{"type": "w_9"}]))
    doc = DocumentState(scan_status="clean", validation_status="rejected", version_no=1)
    (ask,) = plan(s, state("S02", w_9=doc))
    assert (ask.action_type, ask.target) == ("create_task", "primary")
    assert ask.payload["context"]["Why"].startswith("The team said")
    assert ask.idempotency_key.startswith("doc-request:w_9:v2")


def test_a_document_with_no_owning_team_keeps_the_automatic_verdict() -> None:
    doc = DocumentState(scan_status="clean", validation_status="passed", version_no=1)
    assert plan(snap(S02=[{"type": "w_9"}]), state("S02", w_9=doc)) == []
