"""The rules the controller can answer, by mode (``WORKER_RULES``).

``off``: no rule is satisfied (``NoRules``). ``mock``: ``MockRules``, a table and fixed answers, for
tests and the Workflow Runner. ``live``: the pinned rule versions, run by the rule engine
(``LiveRules``, see ``app/rules/live.py``).

The evaluator is made once, at start-up. ``bind`` gives the one to use for an evaluation: the live
rules need the onboarding's snapshot (the pinned rule text) and the evaluation's ``now``; the
others are the same for every evaluation.
"""

from __future__ import annotations

from datetime import datetime
from typing import Protocol, runtime_checkable

from wf_engine.rules import NoRules, RuleEvaluator
from wf_engine.snapshot.models import Snapshot


@runtime_checkable
class RuleProvider(Protocol):
    """An evaluator that has to be bound to a snapshot and a time before it can answer."""

    def bind(self, snapshot: Snapshot, now: datetime) -> RuleEvaluator: ...


def default_rules(mode: str) -> RuleEvaluator:
    """The evaluator for the mode: ``live``, ``mock`` or anything else (``off``)."""
    if mode == "live":
        from app.rules.live import LiveRules

        return LiveRules()
    if mode == "mock":
        from app.rules.mock import MockRules

        return MockRules()
    return NoRules()


def bind(rules: RuleEvaluator | None, snapshot: Snapshot, now: datetime) -> RuleEvaluator:
    """The evaluator for one evaluation of the snapshot at ``now``. None: ``NoRules``."""
    if rules is None:
        return NoRules()
    if isinstance(rules, RuleProvider):
        return rules.bind(snapshot, now)
    return rules
