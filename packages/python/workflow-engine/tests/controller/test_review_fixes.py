"""Fixes from the review of PR 43: an on_event key, one document request, the start of a clock."""

from __future__ import annotations

from datetime import UTC, datetime
from types import SimpleNamespace
from typing import Any

from tests.mini import mini
from wf_engine.actions import _key
from wf_engine.decision.models import StepChange
from wf_engine.documents import _planned
from wf_engine.snapshot.parse import parse_snapshot
from wf_engine.timers import _clock_changes

T0 = datetime(2026, 12, 7, 9, 0, tzinfo=UTC)


def test_an_on_event_action_key_does_not_change_when_its_filled_values_change() -> None:
    """A field the customer edits afterwards must not fire an on_event action again."""
    step: Any = SimpleNamespace(code="S02")
    on_event: Any = SimpleNamespace(fires_when="on_event", position=3)
    on_start: Any = SimpleNamespace(fires_when="on_start", position=3)
    one = {"variables": {"name": "Old Name"}}
    two = {"variables": {"name": "New Name"}}
    assert _key(step, on_event, 1, one) == _key(step, on_event, 1, two)
    assert _key(step, on_start, 1, one) != _key(step, on_start, 1, two)


def test_a_document_two_steps_need_is_requested_once() -> None:
    """The steps that need it are context, not identity: a second step must not queue a second task."""
    base = {"queue": "document_request", "title": "Upload W-9", "step": "S02"}
    one = _planned("S02", 100, "create_task", "q", {**base, "context": {"Needed by": "S02"}}, "doc-request:w9:v1")
    two = _planned("S02", 100, "create_task", "q", {**base, "context": {"Needed by": "S02, S05"}}, "doc-request:w9:v1")
    assert one.idempotency_key == two.idempotency_key


def test_a_step_that_first_becomes_needs_attention_starts_its_clock() -> None:
    """The clock must have run when a later change stops it (needs_attention, then done)."""
    raw = mini()
    raw["sla_targets"] = [
        {
            "clock": "c1",
            "scope": "provider",
            "target": "10 days",
            "warn_after": None,
            "business_hours": False,
            "calendar": None,
        }
    ]
    next(s for s in raw["steps"] if s["code"] == "S01")["clock_events"] = [
        {"fires_when": "on_start", "milestone": "m_start", "clock": "c1", "effect": "start"}
    ]
    snap = parse_snapshot(raw)

    def effects(status: str, previous: str | None) -> list[str]:
        change = StepChange("S01", "s01", 1, status, previous)  # type: ignore[arg-type]
        return [c.effect for c in _clock_changes(snap, [change], T0)]

    assert effects("needs_attention", "waiting") == ["start"]
    assert effects("needs_attention", None) == ["start"]
    assert effects("done", "needs_attention") == [], "it started when it needed attention"
    assert effects("needs_attention", "started") == [], "it started earlier"
