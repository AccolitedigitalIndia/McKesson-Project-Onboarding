"""Runner for the L1.5 eval harness.

Per case: build a WorkflowContext from the spec, call
`evaluate_exception` against the live Anthropic API, run the code
grader and the Haiku model grader, average their scores, return a
typed result. `run_eval` aggregates a dataset run and writes a JSON
artifact to `apps/mckesson-onboard-bff-customer/eval-results/`.

Mirrors `run_test_case` / `run_eval` from
`001_prompt_evals_complete.ipynb`. Future: dataset-generator (the
course's `generate_dataset()` cell) once hand-authoring cases starts
hurting.
"""

from __future__ import annotations

import json
import time
import uuid
from collections import defaultdict
from collections.abc import Callable, Iterable
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from app.llm.client import MODEL_HAIKU, MODEL_SONNET
from app.llm.tools import extract_text
from app.llm.workflow_tools import (
    classify_archetype_tools,
    default_workflow_tools,
)
from app.workflows.markdown_parser import WorkflowDefinition
from app.workflows.registry import load_workflow
from app.workflows.runtime import WorkflowContext, evaluate_exception

from tests.evals.cases import CaseSpec
from tests.evals.graders import (
    ModelGrade,
    SyntaxGrade,
    combine_scores,
    grade_by_model,
    grade_tool_call_shape,
)

DEFAULT_THRESHOLD = 7.0

# Default artifact directory. The harness writes one JSON per `run_eval`
# call here; the directory is git-ignored. Override via `run_eval(results_dir=...)`
# when scripting (e.g. into a tmp_path inside a non-eval test).
DEFAULT_RESULTS_DIR = Path(__file__).parents[2] / "eval-results"


def tools_for_workflow(workflow_name: str) -> list[dict[str, Any]]:
    """Match the production wiring: classify_archetype gets its own
    tool set (commit + clarify); everything else uses the defaults
    (suggest_next_steps + clarify).
    """
    # The per-line `no-any-return` ignores below mirror the same pattern in
    # `app.llm.workflow_tools` — running mypy from the tests/ tree (rather
    # than src/) means the workflow_tools import resolves as Any, and mypy
    # then complains about returning Any from this typed function.
    if workflow_name == "classify_archetype":
        return classify_archetype_tools()  # type: ignore[no-any-return]
    return default_workflow_tools()  # type: ignore[no-any-return]


@dataclass(frozen=True)
class EvalResult:
    """Per-case outcome.

    `prompt_fields` and `prompt_metadata` capture exactly what was
    passed into `WorkflowContext` for this case, so the report can
    show the reader what Claude was reasoning over without them
    having to chase back into the dataset JSON. `output_text` holds
    any free-form text the model emitted alongside its tool call —
    usually empty for the verify/classify workflows (the system
    prompt steers Claude toward tool_use only) but kept here for
    the cases where it isn't.
    """

    case_id: str
    workflow: str
    archetype: str
    exception_type: str
    expected_tool: str
    actual_tool: str | None
    actual_input: dict[str, Any] | None
    syntax_score: int
    syntax_reason: str
    model_score: float
    combined_score: float
    threshold: float
    passed: bool
    model_strengths: list[str]
    model_weaknesses: list[str]
    model_reasoning: str
    under_test_model: str
    grader_model: str
    latency_ms: float
    input_tokens: int
    output_tokens: int
    prompt_fields: dict[str, Any] = field(default_factory=dict)
    prompt_metadata: dict[str, Any] = field(default_factory=dict)
    output_text: str = ""


@dataclass
class EvalRunSummary:
    """Aggregate of a `run_eval` invocation."""

    run_id: str
    started_at: str
    completed_at: str
    under_test_model: str
    grader_model: str
    threshold: float
    total_cases: int
    pass_count: int
    average_score: float
    per_archetype: dict[str, dict[str, float]]
    per_exception_type: dict[str, dict[str, float]]
    results: list[EvalResult] = field(default_factory=list)


def run_test_case(
    case: CaseSpec,
    *,
    threshold: float = DEFAULT_THRESHOLD,
    workflow_def: WorkflowDefinition | None = None,
) -> EvalResult:
    """Run a single case end-to-end: evaluate_exception → graders → result.

    `workflow_def` is an optional cache hand-off: `run_eval` parses each
    workflow once and threads it through, so the same definition isn't
    re-read from disk per case.
    """
    definition = workflow_def if workflow_def is not None else load_workflow(case.workflow)
    tools = tools_for_workflow(case.workflow)
    case_threshold = case.threshold if case.threshold is not None else threshold

    prompt_fields = dict(case.context.fields)
    prompt_metadata = dict(case.context.metadata)

    started = time.monotonic()
    response = evaluate_exception(
        WorkflowContext(fields=prompt_fields, metadata=prompt_metadata),
        case.exception_type,
        definition,
        tools=tools,
    )
    latency_ms = round((time.monotonic() - started) * 1000, 2)

    syntax = grade_tool_call_shape(case, response, tools)
    model = grade_by_model(case, syntax, definition)
    combined = combine_scores(syntax, model)

    return EvalResult(
        case_id=case.case_id,
        workflow=case.workflow,
        archetype=case.archetype.value,
        exception_type=case.exception_type,
        expected_tool=case.expected_tool,
        actual_tool=syntax.actual_tool,
        actual_input=syntax.actual_input,
        syntax_score=syntax.score,
        syntax_reason=syntax.reason,
        model_score=model.score,
        combined_score=combined,
        threshold=case_threshold,
        passed=combined >= case_threshold,
        model_strengths=model.strengths,
        model_weaknesses=model.weaknesses,
        model_reasoning=model.reasoning,
        under_test_model=response.model,
        grader_model=MODEL_HAIKU,
        latency_ms=latency_ms,
        input_tokens=response.usage.input_tokens,
        output_tokens=response.usage.output_tokens,
        prompt_fields=prompt_fields,
        prompt_metadata=prompt_metadata,
        output_text=extract_text(response),
    )


def run_eval(
    cases: Iterable[CaseSpec],
    *,
    threshold: float = DEFAULT_THRESHOLD,
    results_dir: Path | None = None,
    write_artifact: bool = True,
) -> EvalRunSummary:
    """Run every case in `cases`, aggregate, and (by default) write a JSON
    artifact to `results_dir` (default `apps/mckesson-onboard-bff-customer/eval-results/`).

    Workflow definitions are loaded once per name and shared across cases.
    """
    case_list = list(cases)
    started_at = datetime.now(UTC).isoformat()

    workflow_cache: dict[str, WorkflowDefinition] = {}
    results: list[EvalResult] = []
    for case in case_list:
        if case.workflow not in workflow_cache:
            workflow_cache[case.workflow] = load_workflow(case.workflow)
        results.append(
            run_test_case(case, threshold=threshold, workflow_def=workflow_cache[case.workflow])
        )

    completed_at = datetime.now(UTC).isoformat()
    summary = _summarize(
        results,
        started_at=started_at,
        completed_at=completed_at,
        threshold=threshold,
    )

    if write_artifact:
        target_dir = results_dir if results_dir is not None else DEFAULT_RESULTS_DIR
        workflows = {c.workflow for c in case_list}
        workflow_label = next(iter(workflows)) if len(workflows) == 1 else "mixed"
        _write_run_artifacts(summary, target_dir, workflow_label)

    return summary


def _summarize(
    results: list[EvalResult],
    *,
    started_at: str,
    completed_at: str,
    threshold: float,
) -> EvalRunSummary:
    if not results:
        return EvalRunSummary(
            run_id=uuid.uuid4().hex[:12],
            started_at=started_at,
            completed_at=completed_at,
            under_test_model=MODEL_SONNET,
            grader_model=MODEL_HAIKU,
            threshold=threshold,
            total_cases=0,
            pass_count=0,
            average_score=0.0,
            per_archetype={},
            per_exception_type={},
            results=[],
        )

    pass_count = sum(1 for r in results if r.passed)
    average = sum(r.combined_score for r in results) / len(results)

    return EvalRunSummary(
        run_id=uuid.uuid4().hex[:12],
        started_at=started_at,
        completed_at=completed_at,
        under_test_model=results[0].under_test_model,
        grader_model=results[0].grader_model,
        threshold=threshold,
        total_cases=len(results),
        pass_count=pass_count,
        average_score=round(average, 2),
        per_archetype=_group_stats(results, key=lambda r: r.archetype),
        per_exception_type=_group_stats(results, key=lambda r: r.exception_type),
        results=results,
    )


def _group_stats(
    results: list[EvalResult],
    *,
    key: Callable[[EvalResult], str],
) -> dict[str, dict[str, float]]:
    buckets: dict[str, list[EvalResult]] = defaultdict(list)
    for result in results:
        buckets[key(result)].append(result)
    return {
        bucket: {
            "total": float(len(items)),
            "pass_count": float(sum(1 for r in items if r.passed)),
            "average_score": round(sum(r.combined_score for r in items) / len(items), 2),
        }
        for bucket, items in sorted(buckets.items())
    }


def _write_artifact(
    summary: EvalRunSummary,
    results_dir: Path,
    workflow_label: str,
) -> Path:
    results_dir.mkdir(parents=True, exist_ok=True)
    timestamp = summary.started_at.replace(":", "-").replace(".", "-")
    path = results_dir / f"{workflow_label}-{timestamp}.json"
    payload = {
        "run_id": summary.run_id,
        "started_at": summary.started_at,
        "completed_at": summary.completed_at,
        "under_test_model": summary.under_test_model,
        "grader_model": summary.grader_model,
        "threshold": summary.threshold,
        "total_cases": summary.total_cases,
        "pass_count": summary.pass_count,
        "average_score": summary.average_score,
        "per_archetype": summary.per_archetype,
        "per_exception_type": summary.per_exception_type,
        "results": [asdict(r) for r in summary.results],
    }
    path.write_text(json.dumps(payload, indent=2, sort_keys=True), encoding="utf-8")
    return path


def _write_run_artifacts(
    summary: EvalRunSummary,
    results_dir: Path,
    workflow_label: str,
) -> tuple[Path, Path]:
    """Write the JSON + HTML artifact pair for a run.

    HTML import is deferred to call time to avoid the cycle between
    runner.py (defines the dataclasses) and report.py (renders them).
    The renderer is pure, so the cost of repeated imports is negligible.
    """
    from tests.evals.report import render_html_report

    json_path = _write_artifact(summary, results_dir, workflow_label)
    html_path = json_path.with_suffix(".html")
    html_path.write_text(render_html_report(summary), encoding="utf-8")
    return json_path, html_path


def write_session_artifact(
    results: list[EvalResult],
    *,
    started_at: str,
    completed_at: str,
    threshold: float = DEFAULT_THRESHOLD,
    results_dir: Path | None = None,
) -> tuple[Path, Path] | None:
    """Aggregate `results` into a summary and write the JSON + HTML pair.

    Used by the pytest session finalizer in `tests/evals/conftest.py` so a
    parametrized eval run produces the same artifacts as a one-shot
    `run_eval` call. Returns `(json_path, html_path)`, or None if
    `results` is empty (nothing to write).
    """
    if not results:
        return None
    summary = _summarize(
        results,
        started_at=started_at,
        completed_at=completed_at,
        threshold=threshold,
    )
    workflows = {r.workflow for r in results}
    workflow_label = next(iter(workflows)) if len(workflows) == 1 else "mixed"
    target_dir = results_dir if results_dir is not None else DEFAULT_RESULTS_DIR
    return _write_run_artifacts(summary, target_dir, workflow_label)


__all__ = [
    "DEFAULT_RESULTS_DIR",
    "DEFAULT_THRESHOLD",
    "EvalResult",
    "EvalRunSummary",
    "ModelGrade",
    "SyntaxGrade",
    "run_eval",
    "run_test_case",
    "tools_for_workflow",
    "write_session_artifact",
]
