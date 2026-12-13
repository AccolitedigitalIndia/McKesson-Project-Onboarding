"""HTML report renderer for the L1.5 eval harness.

Pure function: turns a typed `EvalRunSummary` into a self-contained
HTML document. No I/O, no live API calls, no external dependencies.
The rendered output is the complete document — caller writes it to
disk.

Mirrors `generate_prompt_evaluation_report` from the course notebook
`002_prompting_completed.ipynb` (cell-2), adapted for our two-grader
combined-score shape and per-archetype + per-exception aggregations.
Every interpolation that could carry user- or model-generated text
goes through `html.escape` — the course version does not, which is a
real XSS hole if any solution criterion or model reasoning contains
`<script>`.
"""

from __future__ import annotations

import json
from datetime import datetime
from html import escape

from tests.evals.runner import EvalResult, EvalRunSummary

# Score-band thresholds for color-coding the combined-score pill.
# `passed` (combined >= per-case threshold) is rendered separately so
# a 7.5/10 case at threshold 7.0 reads as "passed (medium)" rather than
# requiring colors to encode both axes.
_SCORE_HIGH = 8.0
_SCORE_LOW = 6.0

# Static CSS lives outside the f-string interpolations so we don't have
# to double-brace every selector. Light-mode only; matched roughly to
# the course report's palette so the visual diff is small.
_CSS = """
body {
  font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", system-ui, sans-serif;
  line-height: 1.5;
  margin: 0;
  padding: 24px;
  color: #222;
  background: #fafafa;
}
header {
  background: #fff;
  padding: 20px 24px;
  border-radius: 8px;
  box-shadow: 0 1px 3px rgba(0,0,0,0.06);
  margin-bottom: 24px;
}
header h1 { margin: 0 0 6px; font-size: 22px; }
header .meta { margin: 4px 0; font-size: 13px; color: #666; }
header code { font-size: 12px; background: #f0f0f0; padding: 1px 5px; border-radius: 3px; }
.stat-row { display: flex; gap: 12px; flex-wrap: wrap; margin-top: 16px; }
.stat-box {
  flex: 1 1 180px;
  background: #f5f5f5;
  border-radius: 6px;
  padding: 14px 16px;
}
.stat-box .label { font-size: 11px; color: #666; text-transform: uppercase; letter-spacing: 0.5px; }
.stat-box .value { font-size: 22px; font-weight: 600; margin-top: 4px; }
section { margin-bottom: 24px; }
section h2 { font-size: 16px; margin: 0 0 12px; color: #444; }
table {
  width: 100%;
  border-collapse: collapse;
  background: #fff;
  border-radius: 6px;
  overflow: hidden;
  box-shadow: 0 1px 3px rgba(0,0,0,0.06);
}
th {
  background: #4a4a4a;
  color: #fff;
  text-align: left;
  padding: 10px 12px;
  font-size: 12px;
  font-weight: 500;
  text-transform: uppercase;
  letter-spacing: 0.5px;
}
td {
  padding: 10px 12px;
  border-top: 1px solid #eee;
  vertical-align: top;
  font-size: 13px;
}
tr:first-child td { border-top: 0; }
tr.case-detail-row > td {
  padding: 0 12px 8px;
  border-top: 0;
}
table.agg td { font-variant-numeric: tabular-nums; }
table.cases code {
  font-family: "SF Mono", Monaco, Menlo, monospace;
  font-size: 12px;
  background: #f5f5f5;
  padding: 1px 4px;
  border-radius: 3px;
}
.score, .status {
  display: inline-block;
  padding: 3px 9px;
  border-radius: 12px;
  font-weight: 600;
  font-size: 12px;
  font-variant-numeric: tabular-nums;
}
.score-high { background: #d4edda; color: #155724; }
.score-medium { background: #fff3cd; color: #856404; }
.score-low { background: #f8d7da; color: #721c24; }
.status-pass { background: #d4edda; color: #155724; }
.status-fail { background: #f8d7da; color: #721c24; }
.tool-mismatch {
  color: #721c24;
  text-decoration: line-through;
  background: #fbeaec;
}
.tool-arrow { color: #999; margin: 0 6px; }
details { margin-top: 8px; }
details summary {
  cursor: pointer;
  color: #666;
  font-size: 12px;
  padding: 4px 0;
  user-select: none;
}
details > div {
  padding: 12px 14px;
  background: #fafafa;
  border-radius: 4px;
  margin-top: 6px;
}
details h4 {
  margin: 12px 0 4px;
  font-size: 12px;
  color: #555;
  text-transform: uppercase;
  letter-spacing: 0.5px;
}
details ul { margin: 4px 0 0 20px; padding: 0; }
details pre {
  background: #fff;
  border: 1px solid #e8e8e8;
  border-radius: 4px;
  padding: 10px;
  overflow-x: auto;
  font-size: 12px;
  margin: 0;
  font-family: "SF Mono", Monaco, Menlo, monospace;
}
details .footer {
  color: #999;
  font-size: 11px;
  margin-top: 12px;
  font-variant-numeric: tabular-nums;
}
.empty {
  padding: 28px;
  text-align: center;
  color: #999;
  font-style: italic;
  background: #fff;
  border-radius: 6px;
  box-shadow: 0 1px 3px rgba(0,0,0,0.06);
}
"""


def render_html_report(summary: EvalRunSummary) -> str:
    """Render a self-contained HTML report from a typed eval summary.

    No I/O. Returns the complete HTML document; caller is responsible
    for writing it. Empty summaries (zero cases) render a minimal
    placeholder rather than producing nothing — useful breadcrumb when
    the suite skips entirely on a key-less run.
    """
    workflow_label = _workflow_label(summary)
    title = f"Evals — {workflow_label} — {summary.started_at}"

    body_parts = [_render_header(summary, workflow_label)]
    if summary.total_cases == 0:
        body_parts.append(
            '<section><div class="empty">No results — nothing to grade.</div></section>'
        )
    else:
        body_parts.append(_render_aggregation("By archetype", summary.per_archetype))
        body_parts.append(_render_aggregation("By exception type", summary.per_exception_type))
        body_parts.append(_render_cases(summary.results))

    return (
        "<!DOCTYPE html>\n"
        '<html lang="en">\n'
        "<head>\n"
        '  <meta charset="UTF-8">\n'
        f"  <title>{escape(title)}</title>\n"
        f"  <style>{_CSS}</style>\n"
        "</head>\n"
        f"<body>\n{''.join(body_parts)}\n</body>\n"
        "</html>\n"
    )


def _workflow_label(summary: EvalRunSummary) -> str:
    workflows = {r.workflow for r in summary.results}
    if len(workflows) == 1:
        return next(iter(workflows))
    if not workflows:
        return "no-cases"
    return "mixed"


def _render_header(summary: EvalRunSummary, workflow_label: str) -> str:
    pass_rate = 100.0 * summary.pass_count / summary.total_cases if summary.total_cases > 0 else 0.0
    duration = _format_duration(summary.started_at, summary.completed_at)
    pass_rate_text = f"{pass_rate:.0f}% ({summary.pass_count}/{summary.total_cases})"
    return (
        "<header>\n"
        "  <h1>Evals report</h1>\n"
        f'  <p class="meta">{escape(summary.run_id)} · {escape(workflow_label)} · '
        f"started {escape(summary.started_at)} · {escape(duration)}</p>\n"
        f'  <p class="meta">Under test: <code>{escape(summary.under_test_model)}</code> · '
        f"Grader: <code>{escape(summary.grader_model)}</code> · "
        f"Threshold: {summary.threshold}/10</p>\n"
        '  <div class="stat-row">\n'
        f"    {_stat_box('Total cases', str(summary.total_cases))}\n"
        f"    {_stat_box('Average score', f'{summary.average_score:.2f} / 10')}\n"
        f"    {_stat_box('Pass rate', pass_rate_text)}\n"
        f"    {_stat_box('Wall clock', duration)}\n"
        "  </div>\n"
        "</header>\n"
    )


def _stat_box(label: str, value: str) -> str:
    return (
        '<div class="stat-box">'
        f'<div class="label">{escape(label)}</div>'
        f'<div class="value">{escape(value)}</div>'
        "</div>"
    )


def _format_duration(started_at: str, completed_at: str) -> str:
    """Friendly wall-clock string from two ISO timestamps. Returns
    "unknown" on any parse error rather than raising — a malformed
    timestamp shouldn't sink the whole report.
    """
    try:
        start = datetime.fromisoformat(started_at)
        end = datetime.fromisoformat(completed_at)
    except ValueError:
        return "unknown"
    seconds = (end - start).total_seconds()
    if seconds < 0:
        return "unknown"
    if seconds < 60:
        return f"{seconds:.1f}s"
    minutes = int(seconds // 60)
    remainder = seconds - minutes * 60
    return f"{minutes}m {remainder:.0f}s"


def _render_aggregation(title: str, buckets: dict[str, dict[str, float]]) -> str:
    if not buckets:
        return ""
    rows = "".join(
        f"<tr><td>{escape(name)}</td>"
        f"<td>{int(stats['total'])}</td>"
        f"<td>{int(stats['pass_count'])}</td>"
        f"<td>{stats['average_score']:.2f}</td></tr>"
        for name, stats in sorted(buckets.items())
    )
    return (
        "<section>\n"
        f"  <h2>{escape(title)}</h2>\n"
        '  <table class="agg">\n'
        "    <thead><tr><th>Bucket</th><th>Total</th><th>Passed</th>"
        "<th>Avg score</th></tr></thead>\n"
        f"    <tbody>{rows}</tbody>\n"
        "  </table>\n"
        "</section>\n"
    )


def _render_cases(results: list[EvalResult]) -> str:
    rows = "".join(_render_case_row(r) for r in results)
    return (
        "<section>\n"
        "  <h2>Cases</h2>\n"
        '  <table class="cases">\n'
        "    <thead><tr>"
        "<th>Case</th><th>Archetype</th><th>Exception</th><th>Tool</th>"
        "<th>Syntax</th><th>Model</th><th>Combined</th><th>Status</th>"
        "</tr></thead>\n"
        f"    <tbody>{rows}</tbody>\n"
        "  </table>\n"
        "</section>\n"
    )


def _render_case_row(r: EvalResult) -> str:
    """Two-row layout per case: a data row, then a sibling row whose
    single colspan'd cell holds the `<details>` element. The split
    ensures the details panel expands across the full table width
    when opened, instead of pushing the case-id column wide.

    The hardcoded colspan must equal the number of `<th>` columns in
    `_render_cases` (currently 8). If you add a column, update both.
    """
    score_class = _score_class(r.combined_score)
    status_class = "status-pass" if r.passed else "status-fail"
    status_label = "passed" if r.passed else "failed"
    return (
        '<tr class="case-row">'
        f"<td><code>{escape(r.case_id)}</code></td>"
        f"<td>{escape(r.archetype)}</td>"
        f"<td>{escape(r.exception_type)}</td>"
        f"<td>{_render_tool_cell(r)}</td>"
        f"<td>{r.syntax_score}</td>"
        f"<td>{r.model_score:.1f}</td>"
        f'<td><span class="score {score_class}">{r.combined_score:.1f}</span></td>'
        f'<td><span class="status {status_class}">{escape(status_label)}</span></td>'
        "</tr>"
        '<tr class="case-detail-row">'
        f'<td colspan="8">{_render_details(r)}</td>'
        "</tr>"
    )


def _render_tool_cell(r: EvalResult) -> str:
    if r.actual_tool is None:
        return (
            f'<code>{escape(r.expected_tool)}</code><span class="tool-arrow">→</span><em>none</em>'
        )
    if r.actual_tool == r.expected_tool:
        return f"<code>{escape(r.actual_tool)}</code>"
    return (
        f'<code class="tool-mismatch">{escape(r.expected_tool)}</code>'
        f'<span class="tool-arrow">→</span>'
        f"<code>{escape(r.actual_tool)}</code>"
    )


def _render_details(r: EvalResult) -> str:
    """Compose the per-case detail panel.

    Order is (1) grader's verdict — reasoning + strengths/weaknesses,
    (2) what Claude was reasoning over — prompt fields and metadata,
    (3) what Claude produced — output text and tool input,
    (4) run footer (latency + tokens). Inputs first / outputs second
    matches the course report's "Prompt Inputs | Output" cells; the
    grader summary stays on top because it's what the reader
    actually opens the panel to find.
    """
    strengths_html = (
        "".join(f"<li>{escape(s)}</li>" for s in r.model_strengths) or "<li><em>none</em></li>"
    )
    weaknesses_html = (
        "".join(f"<li>{escape(w)}</li>" for w in r.model_weaknesses) or "<li><em>none</em></li>"
    )
    fields_pretty = json.dumps(r.prompt_fields, indent=2, sort_keys=True)
    metadata_pretty = json.dumps(r.prompt_metadata, indent=2, sort_keys=True)
    output_text_display = r.output_text.strip() or "(none — tool call only)"
    tool_input_pretty = (
        json.dumps(r.actual_input, indent=2, sort_keys=True)
        if r.actual_input is not None
        else "(no input — Claude responded with text only)"
    )

    return (
        "<details>"
        "<summary>details</summary>"
        "<div>"
        f"<p>{escape(r.model_reasoning)}</p>"
        f'<p class="meta">Syntax: {escape(r.syntax_reason)}</p>'
        "<h4>Strengths</h4>"
        f"<ul>{strengths_html}</ul>"
        "<h4>Weaknesses</h4>"
        f"<ul>{weaknesses_html}</ul>"
        f"{_labeled_pre('Prompt fields', fields_pretty)}"
        f"{_labeled_pre('Prompt metadata', metadata_pretty)}"
        f"{_labeled_pre('Output text', output_text_display)}"
        f"{_labeled_pre('Tool input', tool_input_pretty)}"
        f'<div class="footer">latency {r.latency_ms:.0f}ms · '
        f"{r.input_tokens} in / {r.output_tokens} out · "
        f"threshold {r.threshold}</div>"
        "</div>"
        "</details>"
    )


def _labeled_pre(label: str, content: str) -> str:
    """Heading + escaped `<pre>` block — the standard shape for the
    JSON / text fields shown in the case detail panel.
    """
    return f"<h4>{escape(label)}</h4><pre>{escape(content)}</pre>"


def _score_class(score: float) -> str:
    if score >= _SCORE_HIGH:
        return "score-high"
    if score < _SCORE_LOW:
        return "score-low"
    return "score-medium"
