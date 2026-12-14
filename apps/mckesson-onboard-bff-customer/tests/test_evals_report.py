"""Unit tests for the L1.5 HTML report renderer.

The renderer is a pure transformation from a typed `EvalRunSummary`
to an HTML string. These tests exercise it directly with synthesized
summaries — no live-API dependency, no parametrize-from-disk dataset
load — so they run as part of the default `pytest` suite.
"""

from __future__ import annotations

from tests.evals.report import render_html_report
from tests.evals.runner import EvalResult, EvalRunSummary


def _make_result(
    *,
    case_id: str = "test-case-1",
    archetype: str = "independent_pharmacy",
    exception_type: str = "missing_required_field",
    expected_tool: str = "suggest_next_steps",
    actual_tool: str | None = "suggest_next_steps",
    syntax_score: int = 10,
    model_score: float = 9.0,
    combined_score: float = 9.5,
    threshold: float = 7.0,
    passed: bool = True,
    model_reasoning: str = "Looks good.",
    model_strengths: list[str] | None = None,
    model_weaknesses: list[str] | None = None,
    prompt_fields: dict[str, object] | None = None,
    prompt_metadata: dict[str, object] | None = None,
    output_text: str = "",
) -> EvalResult:
    return EvalResult(
        case_id=case_id,
        workflow="verify_customer_data",
        archetype=archetype,
        exception_type=exception_type,
        expected_tool=expected_tool,
        actual_tool=actual_tool,
        actual_input={"foo": "bar"} if actual_tool else None,
        syntax_score=syntax_score,
        syntax_reason="ok",
        model_score=model_score,
        combined_score=combined_score,
        threshold=threshold,
        passed=passed,
        model_strengths=model_strengths if model_strengths is not None else ["clear"],
        model_weaknesses=model_weaknesses if model_weaknesses is not None else [],
        model_reasoning=model_reasoning,
        under_test_model="claude-sonnet-4-5",
        grader_model="claude-haiku-4-5",
        latency_ms=1234.0,
        input_tokens=500,
        output_tokens=120,
        prompt_fields=prompt_fields if prompt_fields is not None else {},
        prompt_metadata=prompt_metadata if prompt_metadata is not None else {},
        output_text=output_text,
    )


def _make_summary(results: list[EvalResult]) -> EvalRunSummary:
    if results:
        avg = sum(r.combined_score for r in results) / len(results)
        passed = sum(1 for r in results if r.passed)
    else:
        avg, passed = 0.0, 0
    return EvalRunSummary(
        run_id="abc123def456",
        started_at="2026-04-30T12:00:00+00:00",
        completed_at="2026-04-30T12:01:13+00:00",
        under_test_model="claude-sonnet-4-5",
        grader_model="claude-haiku-4-5",
        threshold=7.0,
        total_cases=len(results),
        pass_count=passed,
        average_score=round(avg, 2),
        per_archetype={},
        per_exception_type={},
        results=results,
    )


class TestEmptySummary:
    def test_empty_returns_complete_html_document(self) -> None:
        html = render_html_report(_make_summary([]))
        assert "<!DOCTYPE html>" in html
        assert "</html>" in html
        assert "No results" in html

    def test_empty_skips_aggregation_and_case_tables(self) -> None:
        html = render_html_report(_make_summary([]))
        assert "By archetype" not in html
        assert "By exception type" not in html
        assert "<table" not in html


class TestPassingCase:
    def test_renders_case_id_and_pass_pill(self) -> None:
        html = render_html_report(_make_summary([_make_result(case_id="alpha-case")]))
        assert "alpha-case" in html
        assert 'class="status status-pass"' in html
        assert ">passed<" in html

    def test_details_row_spans_all_columns(self) -> None:
        # The details panel must render in its own row with colspan
        # matching the table header — otherwise opening it pushes the
        # case-id column wider than every other row in the table.
        html = render_html_report(_make_summary([_make_result()]))
        assert 'class="case-row"' in html
        assert 'class="case-detail-row"' in html
        assert 'colspan="8"' in html

    def test_data_row_does_not_contain_details_block(self) -> None:
        # Regression guard: <details> must live in the detail row, not
        # the data row. If it leaks back into the data row, the table
        # blows out wide on open.
        html = render_html_report(_make_summary([_make_result()]))
        # Slice the first <tr class="case-row">…</tr> and check.
        start = html.index('<tr class="case-row"')
        end = html.index("</tr>", start)
        data_row = html[start:end]
        assert "<details>" not in data_row

    def test_high_score_uses_high_color_class(self) -> None:
        # Class name as a substring would always match the inline CSS
        # definition; check the pill's full class attribute instead.
        html = render_html_report(_make_summary([_make_result(combined_score=9.5)]))
        assert 'class="score score-high"' in html
        assert 'class="score score-low"' not in html

    def test_matching_tool_renders_without_strikethrough(self) -> None:
        html = render_html_report(
            _make_summary(
                [_make_result(expected_tool="suggest_next_steps", actual_tool="suggest_next_steps")]
            )
        )
        assert 'class="tool-mismatch"' not in html


class TestFailingCase:
    def test_low_score_uses_low_color_class(self) -> None:
        html = render_html_report(_make_summary([_make_result(combined_score=3.0, passed=False)]))
        assert 'class="score score-low"' in html
        assert 'class="status status-fail"' in html
        assert ">failed<" in html

    def test_renders_model_reasoning(self) -> None:
        html = render_html_report(
            _make_summary([_make_result(model_reasoning="The tool name was wrong.", passed=False)])
        )
        assert "The tool name was wrong." in html

    def test_tool_mismatch_renders_strikethrough(self) -> None:
        html = render_html_report(
            _make_summary(
                [
                    _make_result(
                        expected_tool="request_clarification",
                        actual_tool="suggest_next_steps",
                        passed=False,
                    )
                ]
            )
        )
        assert 'class="tool-mismatch"' in html
        assert "request_clarification" in html
        assert "suggest_next_steps" in html

    def test_no_tool_call_renders_none_marker(self) -> None:
        html = render_html_report(
            _make_summary([_make_result(actual_tool=None, passed=False, combined_score=0.5)])
        )
        assert "<em>none</em>" in html

    def test_medium_band_when_score_between_low_and_high(self) -> None:
        html = render_html_report(_make_summary([_make_result(combined_score=7.0)]))
        assert 'class="score score-medium"' in html
        assert 'class="score score-high"' not in html
        assert 'class="score score-low"' not in html


class TestEscaping:
    def test_script_tag_in_reasoning_is_escaped(self) -> None:
        html = render_html_report(
            _make_summary([_make_result(model_reasoning="<script>alert('xss')</script>")])
        )
        # The literal `<script>` opener must not survive into the output —
        # if it does, a future "publish report to S3" step would carry an
        # XSS payload. The escaped form is what we want.
        assert "<script>alert" not in html
        assert "&lt;script&gt;alert" in html

    def test_html_in_strengths_list_is_escaped(self) -> None:
        html = render_html_report(
            _make_summary([_make_result(model_strengths=["<img src=x onerror=alert(1)>"])])
        )
        assert "<img src=x" not in html
        assert "&lt;img src=x" in html

    def test_html_in_case_id_is_escaped(self) -> None:
        html = render_html_report(_make_summary([_make_result(case_id="<b>id</b>")]))
        assert "<b>id</b>" not in html
        assert "&lt;b&gt;id&lt;/b&gt;" in html

    def test_html_in_output_text_is_escaped(self) -> None:
        # output_text is direct model output and the most likely
        # vector for a future XSS payload — guard explicitly.
        html = render_html_report(
            _make_summary([_make_result(output_text="<script>alert(1)</script>")])
        )
        assert "<script>alert(1)</script>" not in html
        assert "&lt;script&gt;alert(1)&lt;/script&gt;" in html


class TestPromptInputsAndOutput:
    def test_prompt_fields_section_renders_keys_and_values(self) -> None:
        html = render_html_report(
            _make_summary(
                [_make_result(prompt_fields={"legal_name": "Acme Health", "tax_id": "12-3456789"})]
            )
        )
        assert "Prompt fields" in html
        assert "legal_name" in html
        assert "Acme Health" in html
        assert "12-3456789" in html

    def test_prompt_metadata_section_renders(self) -> None:
        html = render_html_report(
            _make_summary([_make_result(prompt_metadata={"archetype": "ltc_facility"})])
        )
        assert "Prompt metadata" in html
        assert "ltc_facility" in html

    def test_empty_metadata_renders_empty_object(self) -> None:
        html = render_html_report(_make_summary([_make_result(prompt_metadata={})]))
        assert "Prompt metadata" in html
        assert "{}" in html

    def test_output_text_section_renders_text(self) -> None:
        html = render_html_report(
            _make_summary([_make_result(output_text="I'll call the suggest_next_steps tool.")])
        )
        assert "Output text" in html
        assert "I&#x27;ll call the suggest_next_steps tool." in html

    def test_empty_output_text_renders_fallback_marker(self) -> None:
        # Verify/classify cases almost always have empty output_text
        # (system prompt steers toward tool_use only). The fallback
        # marker tells the reader "this isn't missing data, Claude
        # just didn't write any prose."
        html = render_html_report(_make_summary([_make_result(output_text="")]))
        assert "(none — tool call only)" in html

    def test_tool_input_section_renders(self) -> None:
        html = render_html_report(_make_summary([_make_result()]))
        assert "Tool input" in html


class TestAggregations:
    def test_per_archetype_table_rendered_when_present(self) -> None:
        summary = _make_summary([_make_result()])
        summary.per_archetype = {
            "independent_pharmacy": {"total": 5.0, "pass_count": 4.0, "average_score": 8.5},
            "ltc_facility": {"total": 1.0, "pass_count": 1.0, "average_score": 9.0},
        }
        html = render_html_report(summary)
        assert "By archetype" in html
        assert "independent_pharmacy" in html
        assert "ltc_facility" in html

    def test_per_exception_type_table_rendered_when_present(self) -> None:
        summary = _make_summary([_make_result()])
        summary.per_exception_type = {
            "missing_required_field": {"total": 2.0, "pass_count": 2.0, "average_score": 9.0},
        }
        html = render_html_report(summary)
        assert "By exception type" in html
        assert "missing_required_field" in html

    def test_empty_aggregations_skip_their_sections(self) -> None:
        html = render_html_report(_make_summary([_make_result()]))
        assert "By archetype" not in html
        assert "By exception type" not in html


class TestHeader:
    def test_renders_run_id_and_models(self) -> None:
        html = render_html_report(_make_summary([_make_result()]))
        assert "abc123def456" in html
        assert "claude-sonnet-4-5" in html
        assert "claude-haiku-4-5" in html
        assert "Threshold: 7.0/10" in html

    def test_pass_rate_in_stat_box(self) -> None:
        results = [
            _make_result(case_id=f"c{i}", passed=(i < 3), combined_score=8.0 if i < 3 else 4.0)
            for i in range(4)
        ]
        html = render_html_report(_make_summary(results))
        # 3/4 = 75%
        assert "75% (3/4)" in html

    def test_wall_clock_renders_when_under_a_minute(self) -> None:
        summary = _make_summary([_make_result()])
        summary.started_at = "2026-04-30T12:00:00+00:00"
        summary.completed_at = "2026-04-30T12:00:42.500000+00:00"
        html = render_html_report(summary)
        assert "42.5s" in html

    def test_wall_clock_renders_when_over_a_minute(self) -> None:
        # Default fixture summary spans 1m 13s.
        html = render_html_report(_make_summary([_make_result()]))
        assert "1m 13s" in html

    def test_wall_clock_unknown_on_malformed_timestamps(self) -> None:
        summary = _make_summary([_make_result()])
        summary.started_at = "not-a-date"
        html = render_html_report(summary)
        assert "unknown" in html
