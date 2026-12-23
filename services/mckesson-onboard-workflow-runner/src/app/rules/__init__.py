"""The rules the controller can answer, by mode (``WORKER_RULES``)."""

from __future__ import annotations

from workflow_engine.rules import NoRules, RuleEvaluator


def default_rules(mode: str) -> RuleEvaluator:
    """``off``: no rule is satisfied. ``mock``: the required_documents rule from a table.
    ``engine``: the real rule engine (local development only, see ``app/rules/engine.py``).
    """
    if mode == "engine":
        from app.rules.engine import EngineRules

        return EngineRules()
    if mode == "mock":
        from app.rules.mock import MockRules

        return MockRules()
    return NoRules()
