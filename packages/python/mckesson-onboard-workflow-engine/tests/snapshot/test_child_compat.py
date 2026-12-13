"""Phase 1 contract: a workflow that has only a parent is not changed by the child workflow fields.

Child workflows are Phase 2 (designdocs/wf/Child_Workflows_Design.html). The schema and the
snapshot already carry two settings for them, ``Step.when_satisfied`` and ``DataFieldDef.inherit``.
A snapshot published before they existed has neither, and it must parse and run exactly as it did.
A snapshot that carries them with their defaults must run the same way too.

``test_phase_1_does_not_read_the_child_settings`` pins what Phase 1 does with non-default values:
nothing. Phase 2 reads them, and that test is the one to change then. The other tests stay true.
"""

from __future__ import annotations

from typing import Any

import pytest

from tests.controller.test_evaluate import START, decide, saved
from tests.mini import mini
from workflow_engine.decision.models import Decision
from workflow_engine.snapshot.models import Snapshot
from workflow_engine.snapshot.parse import SnapshotError, parse_snapshot
from workflow_engine.state.models import OnboardingState


def raw_snapshot(
    *, when_satisfied: str | None = None, inherit: bool | None = None
) -> dict[str, Any]:
    """The small snapshot. ``None`` leaves the setting out, as a snapshot of the past does."""
    raw = mini()
    raw["data_fields"] += [{"field_key": "a", "data_type": "text", "writer_role": "customer"}]
    for step in raw["steps"]:
        if when_satisfied is not None:
            step["when_satisfied"] = when_satisfied
    for field in raw["data_fields"]:
        if inherit is not None:
            field["inherit"] = inherit
    return raw


def run_to_rest(snap: Snapshot, state: OnboardingState = START, limit: int = 12) -> list[Decision]:
    """Evaluate, write the decision, evaluate again, until nothing changes."""
    rounds: list[Decision] = []
    for _ in range(limit):
        decision = decide(snap, state)
        rounds.append(decision)
        if not decision.changes:
            return rounds
        state = saved(decision, state)
    raise AssertionError("the onboarding did not settle")


def test_a_snapshot_from_before_the_child_settings_parses_with_the_defaults() -> None:
    raw = raw_snapshot()
    assert all("when_satisfied" not in s for s in raw["steps"])
    assert all("inherit" not in f for f in raw["data_fields"])
    snap = parse_snapshot(raw)
    assert {s.when_satisfied for s in snap.steps} == {"run"}
    assert {f.inherit for f in snap.data_fields} == {True}


def test_the_defaults_written_out_are_the_same_snapshot_as_leaving_them_out() -> None:
    assert parse_snapshot(raw_snapshot()) == parse_snapshot(
        raw_snapshot(when_satisfied="run", inherit=True)
    )


@pytest.mark.parametrize("written", [{}, {"when_satisfied": "run", "inherit": True}])
def test_a_parent_only_workflow_runs_the_same_with_or_without_the_settings(
    written: dict[str, Any],
) -> None:
    before = run_to_rest(parse_snapshot(raw_snapshot()))
    after = run_to_rest(parse_snapshot(raw_snapshot(**written)))
    assert after == before
    assert len(before) > 1 and before[0].changes, "the run should do something to compare"


def test_phase_1_does_not_read_the_child_settings() -> None:
    """Change this test when Phase 2 reads ``when_satisfied`` and ``inherit``."""
    plain = run_to_rest(parse_snapshot(raw_snapshot()))
    child_style = run_to_rest(parse_snapshot(raw_snapshot(when_satisfied="skip", inherit=False)))
    assert child_style == plain


def test_an_unknown_child_setting_is_still_refused() -> None:
    """A snapshot written by a newer builder is refused, not half understood."""
    raw = raw_snapshot()
    raw["steps"][0]["when_satisfied_later"] = "skip"
    with pytest.raises(SnapshotError) as caught:
        parse_snapshot(raw)
    assert caught.value.problems == ["steps.0.when_satisfied_later: not valid"]


def test_a_wrong_value_for_when_satisfied_is_refused() -> None:
    with pytest.raises(SnapshotError) as caught:
        parse_snapshot(raw_snapshot(when_satisfied="maybe"))
    assert any("when_satisfied" in p for p in caught.value.problems)
