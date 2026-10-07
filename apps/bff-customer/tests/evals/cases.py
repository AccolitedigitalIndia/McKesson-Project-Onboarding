"""Test-case loader for the L1.5 eval harness.

Cases live as JSON arrays in `datasets/<workflow>.json` and validate
through `CaseSpec` on load. Every field on the wire maps to something
the runner needs at evaluate-time:

- `context.fields` and `context.metadata` rebuild a `WorkflowContext`.
- `exception_type` selects the exception instruction in the workflow def.
- `expected_tool` is what the syntax grader checks Claude actually called.
- `solution_criteria` is plain English consumed by the model grader.

The shape mirrors the course's `{task, format, solution_criteria}` triple,
just adapted to the workflow-runtime contract (course notebook
`001_prompt_evals_complete.ipynb`).
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ConfigDict, Field
from shared_api.schemas import ArchetypeEnum

_DATASETS_DIR = Path(__file__).parent / "datasets"


class CaseContext(BaseModel):
    """Runtime context wrapped by the harness into a WorkflowContext."""

    model_config = ConfigDict(extra="forbid")

    fields: dict[str, Any] = Field(default_factory=dict)
    metadata: dict[str, Any] = Field(default_factory=dict)


class CaseSpec(BaseModel):
    """A single eval case.

    `threshold` is per-case so a known-flappy case can ride at a lower
    bar without lowering the suite-wide pass mark. `acceptable_tools`
    handles the case where the workflow text legitimately permits more
    than one tool (e.g. cross_field_conflict can resolve via either
    suggest_next_steps with a verification plan or request_clarification
    with a primary-site question) — without it, the syntax grader's
    strict expected_tool match would flap on every model coin-flip.
    `expected_tool` stays as the preferred answer for reporting.
    """

    model_config = ConfigDict(extra="forbid")

    case_id: str
    workflow: str
    archetype: ArchetypeEnum
    exception_type: str
    context: CaseContext
    expected_tool: str
    solution_criteria: str
    acceptable_tools: list[str] | None = None
    threshold: float | None = None
    notes: str | None = None


def load_cases(workflow_name: str) -> list[CaseSpec]:
    """Load and validate every case for a workflow.

    Raises FileNotFoundError if the dataset is missing — keeps a typo'd
    workflow name from silently producing an empty parametrize.
    """
    path = _DATASETS_DIR / f"{workflow_name}.json"
    if not path.is_file():
        raise FileNotFoundError(f"No dataset for workflow {workflow_name!r}: {path}")
    raw = json.loads(path.read_text(encoding="utf-8"))
    return [CaseSpec.model_validate(item) for item in raw]
