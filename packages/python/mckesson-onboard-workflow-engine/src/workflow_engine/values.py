"""The values step S07 checks, and the check of each one that is not checked yet.

S07 is the step of the value scope: it has a run for each value, not one for the onboarding, so the
controller does not run it as a step (see ``HANDLED_SCOPES``). Like the documents, it is planned
here. The ``call_adapter`` action of such a step names the fields it checks (``params.fields``) and
the operation that checks one (``value_sources.check_value``). For each of those fields:

=====================================  ========================================================
where the value stands                 what the controller plans
=====================================  ========================================================
no value                               nothing
pending                                the check: one call, naming the field
passed, discrepancy or resolved        nothing: it was checked (a failed check is for a person)
=====================================  ========================================================

The answer sets the status, so a value that is changed is a new version, ``pending`` again, and is
checked again. Each action is keyed by the field and a hash of the value, so a repeat evaluation
plans nothing new. The payload holds the field, never the value. Pure: no I/O.

TODO(value-check-review): not built. When a check fails the value is ``discrepancy`` and nothing
happens: there is no task for a person to review it, as there is for a failed document
(``documents.ROLE_REVIEW``). It needs a task for a reviewer, a task whose approval raises
``value_sources.value.checked`` with the status ``resolved``, and a plan for the ``discrepancy``
stage here.
"""

from __future__ import annotations

import hashlib
import json

from workflow_engine.actions import PlannedAction, _plain
from workflow_engine.snapshot.models import Snapshot
from workflow_engine.state.models import OnboardingState

OPERATION_CHECK = "value_sources.check_value"


def checked_fields(snapshot: Snapshot) -> list[tuple[str, int, str]]:
    """``(step code, action position, field key)`` for every field a value-scope step checks."""
    found: list[tuple[str, int, str]] = []
    for step in snapshot.steps:
        if step.scope != "value" or not step.enabled:
            continue
        for action in step.actions:
            if action.action_type != "call_adapter" or action.adapter_operation != OPERATION_CHECK:
                continue
            found += [(step.code, action.position, str(f)) for f in action.params.get("fields", [])]
    return found


def plan(snapshot: Snapshot, state: OnboardingState) -> list[PlannedAction]:
    """The check of every listed field whose current value is ``pending``.

    TODO(value-check-review): a ``discrepancy`` value gets no review task yet (see the module note).
    """
    planned: list[PlannedAction] = []
    for step, position, key in checked_fields(snapshot):
        if key not in state.values or state.value_statuses.get(key) != "pending":
            continue
        digest = hashlib.sha256(
            json.dumps(_plain(state.values[key]), sort_keys=True).encode()
        ).hexdigest()[:8]
        planned.append(
            PlannedAction(
                step,
                position,
                "on_start",
                "call_adapter",
                OPERATION_CHECK,
                {"operation": OPERATION_CHECK, "inputs": {"field_key": key}},
                (),
                f"value-check:{key}:{digest}",
            )
        )
    return planned
