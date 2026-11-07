"""Domain checks. Pure Python: no web server or database needed."""

from onboard_rules.domain.catalog import load_catalog
from onboard_rules.domain.checks import CheckContext, Issue, run, split
from onboard_rules.domain.format import Rule, parse_rule

from .rule_samples import SEED, rule_text, seed_text

CAT = load_catalog()


def check(
    text: str,
    others: dict[str, Rule] | None = None,
    categories: tuple[str, ...] = ("syntax", "completeness", "conflicts", "quality"),
) -> tuple[Rule | None, list[Issue], list[Issue]]:
    ctx = CheckContext(CAT, others or {})
    rule, issues = run(text, ctx, categories)
    errors, warnings = split(issues)
    return rule, errors, warnings


def test_all_seed_rules_parse_without_errors() -> None:
    files = sorted(SEED.glob("*/*.md"))
    assert len(files) == 14
    parsed = {}
    for f in files:
        r = parse_rule(f.read_text(encoding="utf-8"), CAT)
        parsed[r.id] = r
    for f in files:
        text = f.read_text(encoding="utf-8")
        others = {k: v for k, v in parsed.items() if k != parse_rule(text, CAT).id}
        _, errors, _ = check(text, others)
        assert errors == [], f"{f.name}: {[e.message for e in errors]}"


def test_syntax_error_is_reported_and_stops_other_checks() -> None:
    rule, errors, _ = check("not a rule file")
    assert rule is None
    assert [e.category for e in errors] == ["syntax"]
    assert "---" in errors[0].message


def test_bad_cell_value_is_a_syntax_error() -> None:
    text = rule_text().replace("$2,000,000", "lots")
    _, errors, _ = check(text, categories=("syntax",))
    assert any("row 1" in e.message and e.category == "syntax" for e in errors)


def test_unknown_fact_is_a_completeness_error() -> None:
    text = rule_text().replace(
        "uses: [health_system, annual_spend]", "uses: [health_system, annual_spend, shoe_size]"
    )
    _, errors, _ = check(text, categories=("completeness",))
    assert any("shoe_size" in e.message for e in errors)


def test_too_few_examples_is_a_completeness_error() -> None:
    lines = [
        ln
        for ln in rule_text().splitlines()
        if "Small health system" not in ln and "Just over" not in ln
    ]
    _, errors, _ = check("\n".join(lines), categories=("completeness",))
    assert any("at least 3 examples" in e.message for e in errors)


def test_same_inputs_different_outcomes_is_a_conflict() -> None:
    text = rule_text().replace(
        "| Exactly on the line | No            | $20,000,000  | Automated |",
        "| Exactly on the line | No            | $20,000,000  | Automated |\n"
        "| Contradiction       | No            | $20,000,000  | Monitored |",
    )
    _, errors, _ = check(text, categories=("conflicts",))
    assert any("same inputs but different outcomes" in e.message for e in errors)


def test_overlap_with_another_rule_is_a_warning() -> None:
    other = parse_rule(seed_text("monitored-path"), CAT)
    _, errors, warnings = check(
        rule_text("another-path"), {other.id: other}, categories=("conflicts",)
    )
    assert errors == []
    assert any("may overlap with rule 'monitored-path'" in w.message for w in warnings)


def test_missing_boundary_example_is_a_quality_warning() -> None:
    lines = [ln for ln in rule_text().splitlines() if "Exactly on the line" not in ln]
    _, errors, warnings = check("\n".join(lines), categories=("quality",))
    assert errors == []
    assert any("exactly $20,000,000" in w.message for w in warnings)


def test_boundary_covered_gives_no_boundary_warning() -> None:
    _, _, warnings = check(rule_text(), categories=("quality",))
    assert not any("exactly" in w.message for w in warnings)


def test_missing_fallback_is_a_quality_warning() -> None:
    text = rule_text().replace(
        "3. Otherwise, use the automated path.",
        "3. If annual spend is below $1, use the automated path.",
    )
    _, _, warnings = check(text, categories=("quality",))
    assert any("not a fallback" in w.message for w in warnings)


def test_checks_are_split_by_category() -> None:
    _, errors, warnings = check(rule_text(), categories=("syntax",))
    assert errors == [] and warnings == []
