"""MPL-1078: the pure rules of the case detail (``app.case_detail``), without a database."""

from __future__ import annotations

import json
import uuid

import pytest
from mckesson_db.access import tenant_scope

from app.case_detail import (
    SYSTEM_LABELS,
    CaseDetail,
    conflicting_fields,
    lookup_summary,
    missing_fields,
    notes_query,
    pick_hin,
    readiness,
    reason_of,
    safe_by,
)
from app.repository.identifiers import IdentifierRow
from app.visibility import Viewer

MANDATORY = {
    "all": [
        {"value_present": "legal_name"},
        {"value_present": "address"},
        {"value_present": "primary_contact_email"},
        {"value_present": "specialty"},
        {"value_present": "location_count"},
    ]
}


@pytest.mark.parametrize(
    ("facts", "expected"),
    [
        ({"mandatory_fields_missing": True, "lookups_not_enriched": True}, "missing_fields"),
        ({"lookups_not_enriched": True, "lookups_done": True}, "not_enriched"),
        ({"lookups_done": True, "mandatory_fields_present": True}, "ready"),
        ({"lookups_done": True}, "pending"),  # overridden fields: done, but not ready
        ({"mandatory_fields_present": True}, "pending"),  # lookups still running
        ({}, "pending"),
    ],
)
def test_readiness_follows_the_facts_in_order(facts: dict[str, bool], expected: str) -> None:
    assert readiness(facts) == expected


def test_a_lookup_that_found_the_customer_is_answered_and_matched() -> None:
    s = lookup_summary("hibcc", {"found": True, "hin": "HIN-SECRET", "legal_name": "X"})
    assert (s.answered, s.not_enriched, s.matched) == (True, False, True)


def test_a_lookup_that_did_not_find_the_customer_is_answered_and_not_matched() -> None:
    s = lookup_summary("npi", {"found": False})
    assert (s.answered, s.not_enriched, s.matched) == (True, False, False)


def test_a_lookup_that_did_not_answer_is_not_enriched() -> None:
    s = lookup_summary("lexisnexis", {"not_enriched": True})
    assert (s.answered, s.not_enriched, s.matched) == (False, True, None)


def test_a_lookup_with_no_result_yet_is_neither() -> None:
    s = lookup_summary("npi", None)
    assert (s.answered, s.not_enriched, s.matched) == (False, False, None)


def test_a_result_stored_as_json_text_is_read() -> None:
    s = lookup_summary("npi", json.dumps({"found": True}))
    assert s.matched is True


def test_the_summary_carries_no_value_of_the_result() -> None:
    result = {"found": True, "legal_name": "Patel Secret", "hin": "HIN-SECRET", "email": "a@b.c"}
    dumped = lookup_summary("hibcc", result).model_dump_json()
    for leaked in ("Patel Secret", "HIN-SECRET", "a@b.c"):
        assert leaked not in dumped


def test_conflicting_fields_are_the_names_of_every_mismatch_once_sorted() -> None:
    results = [
        {"found": True, "mismatch": ["legal_name"]},
        {"found": True, "mismatch": ["address", "legal_name"]},
        {"not_enriched": True},
        None,
    ]
    assert conflicting_fields(results) == ["address", "legal_name"]


def test_a_mismatch_entry_that_is_not_a_field_name_is_dropped() -> None:
    results = [{"mismatch": ["Patel Ophthalmology", "a@b.c", 3, {"x": 1}, "address"]}]
    assert conflicting_fields(results) == ["address"]


@pytest.mark.parametrize("empty", ["", [], {}, 0, False])
def test_a_field_is_missing_only_when_it_has_no_value_as_the_engine_decides(empty: object) -> None:
    """The engine's ``value_present`` is ``values.get(field) is not None``: an empty text or list
    is a value. The detail must say the same, or "missing" and "ready" disagree."""
    expression = {"value_present": "specialty"}
    values = {"specialty": empty}
    assert missing_fields(expression, values) == []
    assert missing_fields(expression, {"specialty": None}) == ["specialty"]
    assert missing_fields(expression, {}) == ["specialty"]


def test_missing_fields_are_the_mandatory_fields_with_no_value() -> None:
    values = {"legal_name": "x", "address": {"city": "Austin"}, "primary_contact_email": "e"}
    assert missing_fields(MANDATORY, values) == ["specialty", "location_count"]


def test_no_missing_field_when_all_are_present() -> None:
    values = {k["value_present"]: 1 for k in MANDATORY["all"]}
    assert missing_fields(MANDATORY, values) == []


def test_without_the_fact_the_missing_fields_come_from_the_task_line() -> None:
    assert missing_fields(None, {}, {"Missing fields": "specialty, location_count"}) == [
        "specialty",
        "location_count",
    ]
    assert missing_fields(None, {}, {}) == []
    assert missing_fields(None, {}, {"Missing fields": {"missing": ["x"]}}) == []


def test_the_hin_is_the_customers_own_verified_first() -> None:
    rows = [
        IdentifierRow("hin", "SITE-HIN", "hibcc", "verified", "site-1"),
        IdentifierRow("npi", "1234567893", "e01", "verified"),
        IdentifierRow("hin", "HIN-UNVERIFIED", "e01", "unverified"),
        IdentifierRow("hin", "HIN-0001", "hibcc", "verified"),
    ]
    assert pick_hin(rows) == "HIN-0001"
    assert pick_hin(rows[:3]) == "HIN-UNVERIFIED"
    assert pick_hin(rows[:2]) is None


def test_who_completed_a_task_is_shown_only_as_a_uid_or_a_system_label() -> None:
    uid = str(uuid.uuid4())
    assert safe_by(uid) == uid
    assert safe_by("system") == "system"
    assert safe_by("workflow engine") == "workflow engine"
    assert safe_by("a.shah@example.com") is None
    assert safe_by("Amit Patel") is None
    assert safe_by(None) is None


def test_the_detail_has_the_fields_of_the_interface() -> None:
    assert set(CaseDetail.model_fields) == {
        "status",
        "status_reason",
        "status_note",
        "owner_user_uid",
        "released",
        "readiness",
        "missing_fields",
        "conflicting_fields",
        "hin",
        "lookups",
        "notes",
        # the edge of Step 1 (MPL-1067)
        "changes",
        "status_history",
        "clock",
        "handoff",
    }


_CASE = uuid.UUID("0b6f2a4e-8c1d-4f3a-9e7b-2d5c6a1f0e34")
_ME = uuid.UUID("00000000-0000-0000-0002-000000000101")


def test_the_notes_leave_out_what_the_runner_closed_itself() -> None:
    """A replay's resolution (completed_by 'system') and the engine's own completions are not a
    person's note."""
    lead = Viewer(uid=_ME, roles=frozenset({"onboarding.team_lead"}), scope=tenant_scope([]))
    sql, params = notes_query(_CASE, lead)
    assert "t.completed_by <> ALL(CAST(:system AS text[]))" in sql
    assert set(params["system"]) == SYSTEM_LABELS >= {"system", "workflow engine"}
    assert params["c"] == _CASE


def test_the_notes_are_only_of_tasks_the_viewer_may_see() -> None:
    owner = Viewer(uid=_ME, roles=frozenset({"onboarding.specialist"}), scope=tenant_scope([]))
    sql, params = notes_query(_CASE, owner)
    assert "c.owner_user_uid = :me" in sql and "t.for_user_uid = :me" in sql
    assert params["me"] == _ME
    nobody = Viewer(uid=None, roles=frozenset(), scope=tenant_scope([]))
    assert "AND FALSE" in notes_query(_CASE, nobody)[0]


# ------------------------------------------------------------------------------ status reason
@pytest.mark.parametrize(
    ("to_status", "has_reason", "decided", "expected"),
    [
        ("on_hold", True, "on_hold", "awaiting_customer"),  # the hold's own decision
        ("cancelled", True, "cancelled", "awaiting_customer"),
        # a cancel accepted while the case is on hold, not applied yet: not the hold's reason
        ("on_hold", True, "cancelled", None),
        ("on_hold", True, None, None),  # no current decision
        ("on_hold", False, "on_hold", None),  # the move kept no reason
    ],
)
def test_the_status_reason_is_the_decision_that_asked_for_the_status(
    to_status: str, has_reason: bool, decided: str | None, expected: str | None
) -> None:
    found = reason_of(to_status, has_reason=has_reason, decided=decided, key="awaiting_customer")
    assert found == expected
