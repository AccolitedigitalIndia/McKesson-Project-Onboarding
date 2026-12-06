"""Timers and SLA clocks in evaluate: set, fire, repeat, cancel, and the next wake-up."""

from __future__ import annotations

from dataclasses import replace
from datetime import UTC, datetime, timedelta
from typing import Any

from tests.controller.test_evaluate import START, saved, task
from tests.mini import mini
from wf_engine.controller import evaluate
from wf_engine.decision.models import Decision
from wf_engine.rules import NoRules
from wf_engine.snapshot.models import Snapshot
from wf_engine.snapshot.parse import parse_snapshot
from wf_engine.state.models import ClockState, OnboardingState, TimerState

T0 = datetime(2026, 12, 7, 9, 0, tzinfo=UTC)
SOURCE = "step:S02:1:1"


def reminder(**over: Any) -> dict[str, Any]:
    base = {
        "kind": "reminder",
        "after": "14 days",
        "repeat_gap": "7 days",
        "max_repeats": 3,
        "effect": "send_notice",
        "params": {"template": "nudge", "audience": "customer"},
    }
    return {**base, **over}


def expiry(**over: Any) -> dict[str, Any]:
    base = {"kind": "expiry", "after": "30 days", "effect": "escalate_task"}
    return {**base, **over}


def snap(timers: list[dict[str, Any]], clock: bool = False) -> Snapshot:
    raw = mini()
    raw["data_fields"] += [{"field_key": "a", "data_type": "text", "writer_role": "customer"}]
    for step in raw["steps"]:
        step["actions"] = []
    s02 = next(s for s in raw["steps"] if s["code"] == "S02")
    s02["actions"] = [{**task(1, title="Upload"), "timers": timers}]
    if clock:
        s01 = next(s for s in raw["steps"] if s["code"] == "S01")
        s01["clock_events"] = [
            {"fires_when": "on_done", "milestone": "m_start", "clock": "c1", "effect": "start"}
        ]
        s02["clock_events"] = [
            {"fires_when": "on_done", "milestone": "m_stop", "clock": "c1", "effect": "stop"}
        ]
        raw["sla_targets"] = [
            {
                "clock": "c1",
                "scope": "provider",
                "target": "10 days",
                "warn_after": "8 days",
                "business_hours": False,
                "calendar": None,
            }
        ]
    return parse_snapshot(raw)


def run(s: Snapshot, state: OnboardingState, now: datetime) -> Decision:
    return evaluate(s, state, now, NoRules())


def write(decision: Decision, state: OnboardingState) -> OnboardingState:
    """The state once the decision, its timers and its clocks have been saved."""
    state = saved(decision, state)
    rows = {(t.source, t.kind): t for t in state.timers}
    for c in decision.timer_changes:
        status = {"cancel": "cancelled", "done": "done"}.get(c.op, "pending")
        rows[(c.source, c.kind)] = TimerState(
            c.source, c.kind, c.due_at, c.fired, status, c.step_code
        )
    clocks = dict(state.clocks)
    for cc in decision.clock_changes:
        cur = clocks.get(cc.clock)
        if cc.effect == "start":
            clocks[cc.clock] = ClockState(cc.occurred_at, None, cc.step_code)
        elif cc.effect == "stop" and cur:
            clocks[cc.clock] = replace(cur, stopped_at=cc.occurred_at)
    return replace(state, timers=tuple(rows.values()), clocks=clocks)


def timer_actions(d: Decision) -> list[Any]:
    return [a for a in d.actions if a.fires_when == "on_timer"]


DONE = {"a": "1", "b": "2"}


def test_timers_are_set_when_the_action_is_planned() -> None:
    s = snap([reminder(), expiry()])
    d = run(s, START, T0)
    got = {(c.source, c.kind): c for c in d.timer_changes}
    assert set(got) == {(SOURCE, "reminder"), (SOURCE, "expiry")}
    assert all(c.op == "set" for c in got.values())
    assert got[(SOURCE, "reminder")].due_at == T0 + timedelta(days=14)
    assert d.next_wake_up == T0 + timedelta(days=14)
    assert timer_actions(d) == []


def test_a_step_without_timers_has_no_wake_up() -> None:
    d = run(snap([]), START, T0)
    assert d.timer_changes == () and d.next_wake_up is None


def test_a_saved_timer_is_not_set_again() -> None:
    s = snap([reminder()])
    state = write(run(s, START, T0), START)
    d = run(s, state, T0 + timedelta(days=1))
    assert d.timer_changes == () and d.next_wake_up == T0 + timedelta(days=14)


def test_the_reminder_fires_and_repeats() -> None:
    s = snap([reminder()])
    state = write(run(s, START, T0), START)
    now = T0 + timedelta(days=14)
    d = run(s, state, now)
    (a,) = timer_actions(d)
    assert a.idempotency_key == f"timer:{SOURCE}:reminder:1"
    assert a.action_type == "send_notice" and a.target == "nudge"
    (c,) = d.timer_changes
    assert (c.op, c.fired, c.due_at) == ("move", 1, now + timedelta(days=7))
    assert d.next_wake_up == now + timedelta(days=7)


def test_a_second_wake_up_sends_nothing() -> None:
    s = snap([reminder()])
    state = write(run(s, START, T0), START)
    now = T0 + timedelta(days=14)
    state = write(run(s, state, now), state)
    again = run(s, state, now)
    assert timer_actions(again) == [] and again.timer_changes == ()


def test_a_late_timer_fires_once() -> None:
    s = snap([reminder()])
    state = write(run(s, START, T0), START)
    now = T0 + timedelta(days=100)  # many gaps missed
    d = run(s, state, now)
    assert len(timer_actions(d)) == 1
    (c,) = d.timer_changes
    assert c.due_at == now + timedelta(days=7)


def test_the_last_repeat_ends_the_reminder() -> None:
    s = snap([reminder(max_repeats=2)])
    state = write(run(s, START, T0), START)
    now = T0 + timedelta(days=14)
    state = write(run(s, state, now), state)
    now += timedelta(days=7)
    d = run(s, state, now)
    assert len(timer_actions(d)) == 1
    (c,) = d.timer_changes
    assert (c.op, c.fired) == ("done", 2)
    assert d.next_wake_up is None


def test_the_expiry_escalates_once() -> None:
    s = snap([expiry()])
    state = write(run(s, START, T0), START)
    d = run(s, state, T0 + timedelta(days=30))
    (a,) = timer_actions(d)
    assert a.action_type == "escalate_task" and a.payload["step"] == "S02"
    state = write(d, state)
    assert timer_actions(run(s, state, T0 + timedelta(days=60))) == []


def test_finishing_the_step_cancels_its_timers() -> None:
    s = snap([reminder(), expiry()])
    state = write(run(s, START, T0), START)
    done = replace(state, values={**START.values, **DONE})
    d = run(s, done, T0 + timedelta(days=1))
    assert {c.op for c in d.timer_changes} == {"cancel"}
    assert d.next_wake_up is None
    assert timer_actions(run(s, write(d, done), T0 + timedelta(days=60))) == []


def test_a_timer_that_comes_due_after_the_step_is_done_does_not_fire() -> None:
    s = snap([reminder()])
    state = write(run(s, START, T0), START)
    done = replace(state, values={**START.values, **DONE})
    assert timer_actions(run(s, done, T0 + timedelta(days=20))) == []


def test_a_restarted_step_does_not_use_the_old_timer() -> None:
    s = snap([reminder()])
    state = write(run(s, START, T0), START)
    inst = dict(state.step_instances)
    inst["S02"] = replace(inst["S02"], status="waiting", run_no=2)  # run again, not started yet
    d = run(s, replace(state, step_instances=inst), T0 + timedelta(days=15))
    assert {(c.source, c.op) for c in d.timer_changes} >= {
        (SOURCE, "cancel"),
        ("step:S02:2:1", "set"),
    }
    assert timer_actions(d) == []


def test_the_clock_starts_and_sets_its_timers() -> None:
    s = snap([], clock=True)
    d = run(s, START, T0)
    assert [(c.clock, c.effect, c.step_code) for c in d.clock_changes] == [("c1", "start", "S01")]
    got = {c.kind: c.due_at for c in d.timer_changes if c.source == "clock:c1"}
    assert got == {"reminder": T0 + timedelta(days=8), "expiry": T0 + timedelta(days=10)}
    assert d.next_wake_up == T0 + timedelta(days=8)


def test_the_clock_warns_then_breaches() -> None:
    s = snap([], clock=True)
    state = write(run(s, START, T0), START)
    warn = run(s, state, T0 + timedelta(days=8))
    (a,) = timer_actions(warn)
    assert (a.action_type, a.target) == ("raise_event", "sla_warning")
    assert a.payload["source"] == "clock:c1"
    state = write(warn, state)
    breach = run(s, state, T0 + timedelta(days=10))
    (b,) = timer_actions(breach)
    assert b.target == "sla_breach"


def test_stopping_the_clock_cancels_its_timers() -> None:
    s = snap([], clock=True)
    state = write(run(s, START, T0), START)
    done = replace(state, values={**START.values, **DONE})
    d = run(s, done, T0 + timedelta(days=2))
    assert [c.effect for c in d.clock_changes] == ["stop"]
    assert {c.op for c in d.timer_changes if c.source == "clock:c1"} == {"cancel"}
    assert d.next_wake_up is None


def test_a_clock_that_runs_is_not_started_twice() -> None:
    s = snap([], clock=True)
    state = write(run(s, START, T0), START)
    assert run(s, state, T0 + timedelta(days=1)).clock_changes == ()
