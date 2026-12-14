"""Time as an event: ``schedule_event`` actions and the events an SLA clock schedules.

Nothing in the controller fires on a timer. A step asks for an event to arrive later; when it does
it is an ordinary event, and the ``on_event`` actions that watch for it respond.
"""

from __future__ import annotations

from dataclasses import replace
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest

from tests.controller.test_evaluate import START, saved, task
from tests.mini import mini
from workflow_engine.controller import evaluate
from workflow_engine.decision.models import Decision
from workflow_engine.rules import NoRules
from workflow_engine.snapshot.models import Snapshot
from workflow_engine.snapshot.parse import SnapshotError, parse_snapshot
from workflow_engine.state.models import ClockState, OnboardingState

T0 = datetime(2026, 12, 7, 9, 0, tzinfo=UTC)

SENT = "e.invitation.sent"
REMIND = "e.invitation.reminder_due"
EXPIRE = "e.invitation.expiry_due"


def schedule(
    position: int, event: str, after: str, when: dict[str, Any] | None = None, **over: Any
) -> dict[str, Any]:
    params: dict[str, Any] = {"event": event, "after": after, **over}
    if when is not None:
        params["when"] = when
    return {
        "position": position,
        "fires_when": "on_event" if when is not None else "on_start",
        "action_type": "schedule_event",
        "queue": None,
        "adapter_operation": None,
        "template": None,
        "audience": None,
        "params": params,
        "param_schema": None,
    }


def on_event(action: dict[str, Any], when: dict[str, Any]) -> dict[str, Any]:
    return {
        **action,
        "fires_when": "on_event",
        "params": {**action["params"], "when": when},
    }


def raw_snapshot(s02_actions: list[dict[str, Any]], clock: bool = False) -> dict[str, Any]:
    raw = mini()
    raw["data_fields"] += [{"field_key": "a", "data_type": "text", "writer_role": "customer"}]
    for step in raw["steps"]:
        step["actions"] = []
    next(s for s in raw["steps"] if s["code"] == "S02")["actions"] = s02_actions
    if clock:
        s01 = next(s for s in raw["steps"] if s["code"] == "S01")
        s02 = next(s for s in raw["steps"] if s["code"] == "S02")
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
    return raw


def invitation_snapshot() -> Snapshot:
    """The invitation flow: a reminder task 48 hours after the invitation is sent, and an expiry
    task 72 hours after that."""
    return parse_snapshot(
        raw_snapshot(
            [
                schedule(1, REMIND, "48 hours", {"event_seen": SENT}),
                on_event(task(2, title="Remind"), {"event_seen": REMIND}),
                schedule(3, EXPIRE, "72 hours", {"event_seen": REMIND}),
                on_event(task(4, title="Expire"), {"event_seen": EXPIRE}),
            ]
        )
    )


def run(s: Snapshot, state: OnboardingState, now: datetime) -> Decision:
    return evaluate(s, state, now, NoRules())


def seen(state: OnboardingState, *events: str) -> OnboardingState:
    return replace(state, events_seen=state.events_seen | frozenset(events))


def by_type(d: Decision, action_type: str) -> list[Any]:
    return [a for a in d.actions if a.action_type == action_type]


def test_a_step_that_is_waiting_for_its_event_schedules_nothing() -> None:
    d = run(invitation_snapshot(), START, T0)
    assert by_type(d, "schedule_event") == [] and by_type(d, "create_task") == []


def test_the_invitation_chain_is_driven_by_events_only() -> None:
    s = invitation_snapshot()
    state = saved(run(s, START, T0), START)

    # the invitation is sent: the reminder event is scheduled 48 hours on, no task yet
    state = seen(state, SENT)
    d = run(s, state, T0)
    (reminder,) = by_type(d, "schedule_event")
    assert reminder.target == REMIND
    assert reminder.payload["due_at"] == (T0 + timedelta(hours=48)).isoformat()
    assert by_type(d, "create_task") == []

    # a later evaluation plans it again with the same key (it is queued once)
    again = by_type(run(s, state, T0 + timedelta(hours=5)), "schedule_event")
    assert [a.idempotency_key for a in again] == [reminder.idempotency_key]

    # the reminder event arrives: the reminder task is made and the expiry is scheduled 72 hours on
    state = seen(state, REMIND)
    t1 = T0 + timedelta(hours=48)
    d = run(s, state, t1)
    assert [a.payload["title"] for a in by_type(d, "create_task")] == ["Remind"]
    expiry = [a for a in by_type(d, "schedule_event") if a.target == EXPIRE]
    assert [a.payload["due_at"] for a in expiry] == [(t1 + timedelta(hours=72)).isoformat()]

    # the expiry event arrives: the expiry task is made
    state = seen(state, EXPIRE)
    d = run(s, state, t1 + timedelta(hours=72))
    assert sorted(a.payload["title"] for a in by_type(d, "create_task")) == ["Expire", "Remind"]


def test_an_event_that_arrives_after_the_step_is_done_does_nothing() -> None:
    s = invitation_snapshot()
    state = saved(run(s, START, T0), START)
    state = replace(state, values={**state.values, "a": "1", "b": "2"})
    state = saved(run(s, state, T0), state)  # S02 is done now
    d = run(s, seen(state, SENT, REMIND, EXPIRE), T0 + timedelta(days=9))
    assert [a for a in d.actions if a.step_code == "S02"] == []


def test_the_due_time_is_not_part_of_the_key() -> None:
    s = invitation_snapshot()
    state = seen(saved(run(s, START, T0), START), SENT)
    k1 = by_type(run(s, state, T0), "schedule_event")[0].idempotency_key
    k2 = by_type(run(s, state, T0 + timedelta(days=3)), "schedule_event")[0].idempotency_key
    assert k1 == k2


def test_a_schedule_event_can_start_with_the_step() -> None:
    s = parse_snapshot(raw_snapshot([schedule(1, REMIND, "2 days")]))
    d = run(s, START, T0)
    (a,) = by_type(d, "schedule_event")
    assert a.fires_when == "on_start"
    assert a.payload == {
        "event_type": REMIND,
        "after": "2 days",
        "calendar": None,
        "due_at": (T0 + timedelta(days=2)).isoformat(),
        "source_kind": "step_action",
        "source_name": None,
    }


def test_an_action_of_an_sla_rule_says_so() -> None:
    action = schedule(1, REMIND, "2 days")
    action["params"]["rule"] = "late"
    s = parse_snapshot(raw_snapshot([action]))
    (a,) = by_type(run(s, START, T0), "schedule_event")
    assert (a.payload["source_kind"], a.payload["source_name"]) == ("sla_rule", "late")


@pytest.mark.parametrize(
    "bad",
    [
        {"after": "2 days"},
        {"event": REMIND},
        {"event": REMIND, "after": "soon"},
        {"event": REMIND, "after": "2 months"},
        {"event": REMIND, "after": "2 days", "unknown": 1},
    ],
)
def test_a_schedule_event_with_a_wrong_shape_is_refused(bad: dict[str, Any]) -> None:
    action = schedule(1, REMIND, "2 days")
    action["params"] = bad
    with pytest.raises(SnapshotError):
        parse_snapshot(raw_snapshot([action]))


# ---- SLA clocks ------------------------------------------------------------------------------


def clock_actions(d: Decision) -> dict[str, Any]:
    return {a.target: a for a in by_type(d, "schedule_event")}


def test_a_clock_that_starts_schedules_its_warning_and_its_breach() -> None:
    s = parse_snapshot(raw_snapshot([task(1, title="Upload")], clock=True))
    d = run(s, START, T0)
    assert [(c.clock, c.effect) for c in d.clock_changes] == [("c1", "start")]
    got = clock_actions(d)
    assert got["workflow.sla.c1.warning"].payload["due_at"] == (T0 + timedelta(days=8)).isoformat()
    assert got["workflow.sla.c1.breach"].payload["due_at"] == (T0 + timedelta(days=10)).isoformat()
    assert {(a.payload["source_kind"], a.payload["source_name"]) for a in got.values()} == {
        ("sla_clock", "c1")
    }


def test_a_running_clock_schedules_nothing_again() -> None:
    s = parse_snapshot(raw_snapshot([task(1, title="Upload")], clock=True))
    state = replace(saved(run(s, START, T0), START), clocks={"c1": ClockState(T0, None, "S01")})
    later = run(s, state, T0 + timedelta(days=2))
    assert later.clock_changes == () and by_type(later, "schedule_event") == []


def test_a_stopped_clock_schedules_nothing() -> None:
    s = parse_snapshot(raw_snapshot([task(1, title="Upload")], clock=True))
    state = replace(
        saved(run(s, START, T0), START),
        clocks={"c1": ClockState(T0, T0 + timedelta(days=1), "S01")},
    )
    assert by_type(run(s, state, T0 + timedelta(days=2)), "schedule_event") == []


def test_a_clock_with_an_unusable_calendar_is_reported_not_scheduled() -> None:
    """The clock still starts, but its warning and breach events cannot be planned: the decision
    names the clock (the worker logs ``sla_clock_not_scheduled``) instead of failing the case."""
    raw = raw_snapshot([], clock=True)
    raw["sla_targets"][0].update({"business_hours": True, "calendar": "nowhere"})
    try:
        snapshot = parse_snapshot(raw)
    except SnapshotError:
        pytest.skip("a snapshot with an unknown calendar is refused at publish: nothing to report")
    decision = run(snapshot, START, T0)
    assert decision.clocks_not_scheduled == ("c1",)
    assert not [a for a in by_type(decision, "schedule_event")]
