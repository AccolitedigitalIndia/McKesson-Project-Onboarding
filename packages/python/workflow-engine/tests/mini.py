"""A small snapshot to test with: five facts, four steps, one rule."""

from __future__ import annotations

import copy
from typing import Any


def step(
    code: str,
    name: str,
    deps: list[tuple[str, dict[str, Any]]],
    done: dict[str, Any],
    scope: str = "onboarding",
) -> dict[str, Any]:
    return {
        "code": code,
        "step_key": name.lower().replace(" ", "_"),
        "name": name,
        "scope": scope,
        "who": ["system"],
        "enabled": True,
        "done_when": done,
        "dependencies": [
            {"label": label, "condition": cond, "is_material": False, "expiry": None}
            for label, cond in deps
        ],
        "actions": [],
        "change_response": None,
        "clock_events": [],
    }


def fact(key: str, expr: dict[str, Any], rule: str | None = None) -> dict[str, Any]:
    return {
        "fact_key": key,
        "label": key.replace("_", " "),
        "scope": "onboarding",
        "rule": rule,
        "expression": expr,
    }


MINI: dict[str, Any] = {
    "workflow_key": "mini",
    "version_no": 1,
    "rule_versions": [
        {
            "rule": "r1",
            "version": 1,
            "kind": "decision",
            "expression": {"markdown": "x", "state": "approved"},
        }
    ],
    "sla_targets": [],
    "facts": [
        fact("started", {"event_seen": "e.start"}),
        fact("exists", {"case_exists": True}),
        fact("email_known", {"value_present": "email"}),
        fact("launched", {"decision_is": {"kind": "launch", "outcomes": ["confirmed"]}}),
        fact("s01_done", {"step_done": "S01"}),
        fact("rule_ok", {"rule_satisfied": "r1"}, rule="r1"),
        fact("ready", {"all": [{"fact": "s01_done"}, {"fact": "launched"}]}),
    ],
    "steps": [
        step(
            "S01", "Start", [("The start event arrived", {"fact": "started"})], {"fact": "exists"}
        ),
        step(
            "S02",
            "Lookups",
            [("The onboarding exists", {"fact": "exists"})],
            {"all": [{"value_present": "a"}, {"value_present": "b"}]},
        ),
        step(
            "S03",
            "Launch",
            [
                ("Ready to launch", {"fact": "ready"}),
                ("The email is known", {"fact": "email_known"}),
            ],
            {"decision_is": {"kind": "launch", "outcomes": ["confirmed"]}},
        ),
        step(
            "S04", "Rules", [("The rule holds", {"fact": "rule_ok"})], {"task_complete": "credit"}
        ),
    ],
    "parameters": {},
    "data_fields": [{"field_key": "email", "data_type": "text", "writer_role": "customer"}],
    "document_types": [],
    "calendars": [],
}


def mini() -> dict[str, Any]:
    """A fresh copy, so a test can change it."""
    return copy.deepcopy(MINI)
