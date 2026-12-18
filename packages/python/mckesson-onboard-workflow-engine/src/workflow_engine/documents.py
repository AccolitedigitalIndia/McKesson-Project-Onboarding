"""The documents a step needs, and what to do about each one that is not verified.

A step may list the documents it needs before it is done (``Step.documents``: a document type, or
the types a rule gives). For every document that a *started* step needs, in order:

=================================  ========================================================
where the document stands          what the controller plans
=================================  ========================================================
none, or it failed the scan        ask for it: a task for the customer, with an upload link
uploaded, the scan not back        nothing: the scan is running
scanned clean, not yet checked     the check: ``document_ai.validate_document``
the check failed                   a task for a person to review it
checked and passed, or resolved    nothing: it is verified
=================================  ========================================================

A document type that names an owning team (``Snapshot.document_owners``, from the catalogue) is
decided by a person, always: after the automatic check, whatever it said, a task for that team asks
"valid or not valid". Valid verifies the document. Not valid (with a note) asks the customer to
upload it again, as a new version. A type with no owning team keeps the table above.

A document that two steps need is asked for once. Each action is keyed by the document type and
its version, so a repeat evaluation plans nothing new, and a new version (a new upload) is a new
request. Pure: no I/O.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Iterable, Mapping
from typing import Any
from urllib.parse import urlencode

from workflow_engine.actions import PlannedAction
from workflow_engine.rules import RuleEvaluator
from workflow_engine.snapshot.models import Snapshot
from workflow_engine.state.models import DocumentState, OnboardingState

# Who the tasks are for (a role of ``onboard.auth_group`` and the kind of user): the customer's
# primary contact uploads, and staff with the document review permission look at a failed check.
ROLE_REQUEST, USER_TYPE_REQUEST = "primary", "external"
ROLE_REVIEW, USER_TYPE_REVIEW = "onboarding.specialist", "internal"
OPERATION_CHECK = "document_ai.validate_document"
CHECK_EVENT = "document_ai.document.checked"

# the stages, in the words the Workflow Runner shows
MISSING = "missing"
SCANNING = "scanning"
INFECTED = "infected"
CHECKING = "checking"
FAILED = "failed"
DECIDING = "deciding"  # the owning team decides whether it is valid
REJECTED = "rejected"  # the team said it is not valid: asked for again
VERIFIED = "verified"


def stage(doc: DocumentState | None, *, owned: bool = False) -> str:
    """Where one document stands. ``owned``: a team decides this type (see the module docstring)."""
    if doc is None:
        return MISSING
    if doc.scan_status == "infected":
        return INFECTED
    if doc.scan_status != "clean":
        return SCANNING
    if doc.validation_status == "rejected":
        return REJECTED
    if doc.validation_status == "resolved":
        return VERIFIED
    if owned and doc.validation_status in ("passed", "discrepancy"):
        return DECIDING
    if doc.validation_status == "passed":
        return VERIFIED
    if doc.validation_status == "discrepancy":
        return FAILED
    return CHECKING


def required(
    snapshot: Snapshot, state: OnboardingState, rules: RuleEvaluator, started: Iterable[str]
) -> dict[str, list[str]]:
    """Document type -> the started steps that need it, in step order."""
    known = set(snapshot.document_types)
    started = set(started)
    need: dict[str, list[str]] = {}
    for step in snapshot.steps:
        if step.code not in started:
            continue
        for req in step.documents:
            keys = (req.type,) if req.type else rules.documents(str(req.from_rule), state)
            for key in keys:
                if key in known and step.code not in need.setdefault(key, []):
                    need[key].append(step.code)
    return need


def _planned(
    step: str, position: int, kind: str, target: str, payload: dict[str, Any], key: str
) -> PlannedAction:
    digest = hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()[:8]
    return PlannedAction(step, position, "on_start", kind, target, payload, (), f"{key}:{digest}")


def plan(
    snapshot: Snapshot, state: OnboardingState, rules: RuleEvaluator, started: Iterable[str]
) -> list[PlannedAction]:
    """The actions for every needed document that is not verified."""
    onboarding = str(state.attributes.get("onboarding_id", ""))
    planned: list[PlannedAction] = []
    for position, (key, steps) in enumerate(required(snapshot, state, rules, started).items()):
        doc = state.documents.get(key)
        owner = snapshot.document_owners.get(key)
        where = stage(doc, owned=owner is not None)
        version = doc.version_no if doc else 0
        name = snapshot.document_names.get(key, key)
        step = steps[0]
        at = 100 + position
        if where in (MISSING, INFECTED, REJECTED):
            context = {
                "Document": name,
                "Document type": key,
                "Needed by": ", ".join(steps),
                "Upload link": "/documents/upload?"
                + urlencode({"onboarding_id": onboarding, "document_type": key}),
            }
            if where == INFECTED:
                context["Why"] = "The last file did not pass the virus scan. Upload it again."
            if where == REJECTED:
                context["Why"] = "The team said the last file is not valid. Upload it again."
            payload: dict[str, Any] = {
                "title": f"Upload {name}",
                "context": context,
                "step": step,
                "role": ROLE_REQUEST,
                "user_type": USER_TYPE_REQUEST,
            }
            kind, target, tag = "create_task", ROLE_REQUEST, f"doc-request:{key}:v{version + 1}"
        elif where == CHECKING and doc is not None:
            payload = {
                "operation": OPERATION_CHECK,
                "inputs": {
                    "document_type": key,
                    "version": version,
                    "file_name": doc.file_name or "",
                },
            }
            kind, target, tag = "call_adapter", OPERATION_CHECK, f"doc-check:{key}:v{version}"
        elif where == DECIDING and owner is not None:
            payload = {
                "title": f"Validate {name}",
                "context": {
                    "Document": name,
                    "Document type": key,
                    "Version": str(version),
                    "File": (doc.file_name or "") if doc else "",
                    "Automatic check": "failed"
                    if doc and doc.validation_status == "discrepancy"
                    else "passed",
                    "Needed by": ", ".join(steps),
                },
                "answers": [
                    {
                        "status": "valid",
                        "label": "Valid",
                        "event": CHECK_EVENT,
                        "event_status": "resolved",
                    },
                    {
                        "status": "not_valid",
                        "label": "Not valid",
                        "event": CHECK_EVENT,
                        "event_status": "rejected",
                        "requires_note": True,
                    },
                ],
                "on_complete": {"event": CHECK_EVENT, "data": {"document_type": key}},
                "step": step,
                "role": owner,
                "user_type": USER_TYPE_REVIEW,
            }
            kind, target, tag = "create_task", owner, f"doc-decision:{key}:v{version}"
        elif where == FAILED:
            payload = {
                "title": f"Review the failed check of {name}",
                "context": {
                    "Document": name,
                    "Document type": key,
                    "Version": str(version),
                    "Needed by": ", ".join(steps),
                },
                "on_complete": {
                    "event": CHECK_EVENT,
                    "status": "resolved",
                    "data": {"document_type": key},
                },
                "step": step,
                "role": ROLE_REVIEW,
                "user_type": USER_TYPE_REVIEW,
            }
            kind, target, tag = "create_task", ROLE_REVIEW, f"doc-review:{key}:v{version}"
        else:
            continue
        planned.append(_planned(step, at, kind, target, payload, tag))
    return planned


def stages(
    snapshot: Snapshot, state: OnboardingState, rules: RuleEvaluator, started: Iterable[str]
) -> Mapping[str, tuple[str, list[str]]]:
    """For the Workflow Runner: document type -> (stage, the steps that need it)."""
    return {
        k: (stage(state.documents.get(k), owned=k in snapshot.document_owners), steps)
        for k, steps in required(snapshot, state, rules, started).items()
    }
