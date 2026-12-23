"""The duplicate rule of an event type: parsing it and building the key (no database)."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

import pytest

from app.errors import ApiError
from app.runtime.dedupe import (
    DedupeRule,
    DedupeRuleInvalid,
    build_key,
    correction_key,
    parse_rule,
    value_part_keys,
)
from app.schemas import EventIn


def _event(**changes: Any) -> EventIn:
    body: dict[str, Any] = {
        "event_type": "salesforce.credit.decision",
        "dedupe_key": "the-senders-own-key",
        "subject": {"opportunity_id": "006AB"},
        "status": "approved",
    }
    body.update(changes)
    return EventIn.model_validate(body)


RULE = DedupeRule(("event_type", "subject.ident", "status"))


def test_no_rule_is_no_rule() -> None:
    assert parse_rule(None) is None


def test_a_rule_is_read_with_ignore_as_the_default() -> None:
    rule = parse_rule({"parts": ["event_type", "subject.ident"]})
    assert rule == DedupeRule(("event_type", "subject.ident"), "ignore")
    assert not rule.corrects


def test_accept_as_correction_is_read() -> None:
    rule = parse_rule({"parts": ["subject.ident"], "on_duplicate": "accept_as_correction"})
    assert rule is not None and rule.corrects


@pytest.mark.parametrize(
    "raw",
    [
        {},
        {"parts": []},
        {"parts": "subject.ident"},
        {"parts": ["subject.ident", "subject.ident"]},
        {"parts": ["payload.email"]},
        {"parts": ["values."]},
        {"parts": ["values.Bad Key"]},
        {"parts": [1]},
        {"parts": [f"values.f{i}" for i in range(9)]},
        {"parts": ["subject.ident"], "on_duplicate": "drop"},
        {"parts": ["subject.ident"], "window_seconds": 60},
    ],
)
def test_a_rule_the_runner_cannot_apply_is_refused(raw: dict[str, Any]) -> None:
    with pytest.raises(DedupeRuleInvalid):
        parse_rule(raw)


def test_the_value_parts_are_the_keys_to_check_as_not_personal() -> None:
    rule = DedupeRule(("event_type", "values.annual_revenue", "values.customer_name"))
    assert value_part_keys(rule) == ["annual_revenue", "customer_name"]


def test_the_same_parts_give_the_same_key_whatever_the_sender_sent() -> None:
    a = build_key(RULE, _event(dedupe_key="sender-a"))
    b = build_key(RULE, _event(dedupe_key="sender-b", data={"other": 1}))
    assert a == b
    assert a.startswith("dd1:") and len(a) < 200


def test_a_different_part_gives_a_different_key() -> None:
    assert build_key(RULE, _event(status="approved")) != build_key(RULE, _event(status="declined"))
    other = _event(subject={"opportunity_id": "006ZZ"})
    assert build_key(RULE, _event()) != build_key(RULE, other)


def test_the_event_type_is_always_in_the_key() -> None:
    rule = DedupeRule(("subject.ident",))
    other_type = _event(event_type="salesforce.credit.review")
    assert build_key(rule, _event()) != build_key(rule, other_type)


def test_the_key_does_not_hold_the_business_id() -> None:
    assert "006AB" not in build_key(RULE, _event())


def test_a_value_part_is_read_from_values_in_a_stable_form() -> None:
    rule = DedupeRule(("values.volume",))
    a = build_key(rule, _event(values={"volume": {"b": 1, "a": 2}}))
    b = build_key(rule, _event(values={"volume": {"a": 2, "b": 1}}))
    assert a == b


def test_occurred_at_can_be_a_part() -> None:
    rule = DedupeRule(("subject.ident", "occurred_at"))
    first = build_key(rule, _event(occurred_at=datetime(2026, 12, 1, tzinfo=UTC)))
    second = build_key(rule, _event(occurred_at=datetime(2026, 12, 2, tzinfo=UTC)))
    assert first != second


@pytest.mark.parametrize(
    ("rule", "event", "part"),
    [
        (DedupeRule(("status",)), _event(status=None), "status"),
        (DedupeRule(("occurred_at",)), _event(), "occurred_at"),
        (DedupeRule(("values.volume",)), _event(), "values.volume"),
    ],
)
def test_a_missing_part_is_refused_with_its_name_and_no_value(
    rule: DedupeRule, event: EventIn, part: str
) -> None:
    with pytest.raises(ApiError) as caught:
        build_key(rule, event)
    assert caught.value.status_code == 422
    assert caught.value.code == "dedupe_field_missing"
    assert part in caught.value.message
    assert "006AB" not in caught.value.message


def test_a_correction_gets_the_key_and_a_number() -> None:
    assert correction_key("dd1:abc", 1) == "dd1:abc#2"
    assert correction_key("dd1:abc", 2) == "dd1:abc#3"
