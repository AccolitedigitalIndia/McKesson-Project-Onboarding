"""An onboarding on hold: only the on_event actions that say ``while_held`` are looked at."""

from __future__ import annotations

from dataclasses import replace
from typing import Any

import pytest

from tests.controller.test_evaluate import NOW, START, decide, on_event, saved, snapshot
from workflow_engine.controller import evaluate_held
from workflow_engine.rules import NoRules
from workflow_engine.snapshot.parse import SnapshotError


def with_mode(position: int, mode: str | None) -> dict[str, Any]:
    action = on_event(position, {"event_seen": "e.start"})
    if mode is not None:
        action["params"]["while_held"] = mode
    return action


def held_state(snap: Any) -> Any:
    running = saved(decide(snap), START)
    return replace(running, case_status="on_hold")


def test_a_run_action_is_planned_a_skip_is_dropped_and_the_rest_waits() -> None:
    snap = snapshot(S02=[with_mode(1, "run"), with_mode(2, "skip"), with_mode(3, None)])
    decision = evaluate_held(snap, held_state(snap), NOW, NoRules())
    assert [a.position for a in decision.actions] == [1]
    assert [a.position for a in decision.skipped] == [2]
    assert not decision.changes and not decision.clock_changes and decision.status_change is None


def test_a_step_that_has_not_started_plans_nothing_while_held() -> None:
    snap = snapshot(S03=[with_mode(1, "run")])
    decision = evaluate_held(snap, replace(START, case_status="on_hold"), NOW, NoRules())
    assert decision.actions == () and decision.skipped == ()


def test_after_the_resume_a_skipped_action_has_the_same_key_so_it_is_not_queued_again() -> None:
    snap = snapshot(S02=[with_mode(2, "skip")])
    state = held_state(snap)
    dropped = evaluate_held(snap, state, NOW, NoRules()).skipped
    resumed = decide(snap, replace(state, case_status="active")).actions
    assert [a.idempotency_key for a in dropped] == [a.idempotency_key for a in resumed]


def test_while_held_is_one_of_run_or_skip_on_an_on_event_action() -> None:
    from tests.controller.test_evaluate import snapshot_raw
    from workflow_engine.snapshot.parse import parse_snapshot

    bad = snapshot_raw(S02=[with_mode(1, "later")])
    with pytest.raises(SnapshotError):
        parse_snapshot(bad)
    on_start = snapshot_raw(S02=[{**with_mode(1, "run"), "fires_when": "on_start"}])
    with pytest.raises(SnapshotError):
        parse_snapshot(on_start)
