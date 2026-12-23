"""The ``task`` payload of a ``create_task`` action.

A ``create_task`` action may describe the task it raises as one object, ``params.task``, instead of
loose keys::

    "task": {
        "title": "Mandatory fields are missing: correct them, or override with a reason",
        "role": "bd.sales_ae",
        "user_type": "internal",
        "raised_when": {"fact": "mandatory_fields_missing"},
        "context_shown": {"Customer": "case.tenant_name", "Opportunity": "case.opportunity_id"},
        "mandatory_fields_fact": "mandatory_fields_present = ... all present"
    }

It is configuration: it is stored in the workflow like every other param and published with the
version. ``expand_task_params`` turns it into the keys the engine reads (``title``, ``role``,
``user_type``, ``priority``, ``open_question``, ``assign_round_robin``, ``auto_assign_owner``,
``when`` from ``raised_when``, ``context`` from ``context_shown``) when an ``Action`` is built, so
everything that reads an action sees one shape. The ``task`` key itself is kept. A loose key written
next to ``task`` wins (and is reported by ``task_problems``).

``context_shown`` values are a source as text, ``"<kind>.<name>"``: ``case.tenant_name``,
``field.legal_name``, ``identifier.npi``, ``optional.lexisnexis_result`` and
``missing.legal_name,address`` (a list of fields). A value that is already a source object
(``{"case": "tenant_name"}``) is kept as it is. ``mandatory_fields_fact`` is text for the person who
reads the configuration (the fact that holds the list of mandatory fields): the engine ignores it.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

# keys of ``task`` copied as they are
_COPIED = (
    "title",
    "role",
    "user_type",
    "priority",
    "open_question",
    "assign_round_robin",
    "auto_assign_owner",
)
# keys of ``task`` the engine does not read (text for people)
_INFORMATION = ("mandatory_fields_fact",)
TASK_KEYS = frozenset({*_COPIED, *_INFORMATION, "raised_when", "context_shown"})
_SOURCE_KINDS = ("case", "field", "identifier", "optional")


def source_from_text(text: str) -> Any:
    """``"case.tenant_name"`` -> ``{"case": "tenant_name"}``; other text stays as it is."""
    kind, dot, rest = text.partition(".")
    if not dot or not rest:
        return text
    if kind in _SOURCE_KINDS:
        return {kind: rest}
    if kind == "missing":
        return {"missing": [name.strip() for name in rest.split(",") if name.strip()]}
    return text


def expand_task_params(params: Mapping[str, Any]) -> dict[str, Any]:
    """``params`` with the keys of ``params['task']`` added where they are not already set."""
    task = params.get("task")
    out = dict(params)
    if not isinstance(task, dict):
        return out
    for key in _COPIED:
        if key in task:
            out.setdefault(key, task[key])
    if "raised_when" in task:
        out.setdefault("when", task["raised_when"])
    shown = task.get("context_shown")
    if isinstance(shown, dict):
        out.setdefault(
            "context",
            {
                label: source_from_text(src) if isinstance(src, str) else src
                for label, src in shown.items()
            },
        )
    return out


def task_problems(params: Mapping[str, Any]) -> list[str]:
    """What is wrong with ``params['task']``, as messages (empty if it is fine or absent)."""
    if "task" not in params:
        return []
    task = params["task"]
    if not isinstance(task, dict):
        return ["task is an object: title, role, user_type, raised_when, context_shown, ..."]
    problems = [f"task: unknown key {k!r}" for k in sorted(set(task) - TASK_KEYS)]
    shown = task.get("context_shown")
    if shown is not None and not (
        isinstance(shown, dict) and all(isinstance(label, str) for label in shown)
    ):
        problems.append(
            "task.context_shown is an object: label -> source, such as 'case.tenant_name'"
        )
    elif isinstance(shown, dict):
        problems += [
            f"task.context_shown: {label!r} is not a source such as 'case.tenant_name'"
            for label, src in shown.items()
            if isinstance(src, str) and source_from_text(src) == src
        ]
    # a loose key next to ``task`` wins when the snapshot is loaded: one that differs is a mistake
    pairs = [(k, k) for k in _COPIED] + [("raised_when", "when")]
    problems += [
        f"{loose!r} is set in task and differs next to it: keep it in task only"
        for key, loose in pairs
        if key in task and loose in params and params[loose] != task[key]
    ]
    return problems
