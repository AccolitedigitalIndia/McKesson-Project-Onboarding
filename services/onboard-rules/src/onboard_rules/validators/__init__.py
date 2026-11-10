"""Rule validators (WI-6): syntax, completeness, conflicts and quality.

Pure functions over the shared rule model (`rule_schema.Rule`). They read no database and call no
service: the caller passes the fact catalog and the other rules in a `ValidationContext`. Checks are
deterministic code, never AI.

    report = validate(rule_text, ValidationContext(catalog, other_rules))
    report.valid, report.errors, report.warnings

Errors block submitting; warnings do not. Each message says what is wrong and what to do.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence

from rule_schema import Rule

from .catalog_adapter import CatalogAdapter
from .completeness import check_completeness
from .conflicts import check_conflicts
from .context import FactCatalog, StaticCatalog, ValidationContext
from .issues import CATEGORIES, Category, Issue, Report
from .quality import check_quality
from .syntax import check_syntax

__all__ = [
    "CATEGORIES",
    "CatalogAdapter",
    "FactCatalog",
    "Issue",
    "Report",
    "StaticCatalog",
    "ValidationContext",
    "check_completeness",
    "check_conflicts",
    "check_quality",
    "check_syntax",
    "validate",
]

_CHECKS: dict[Category, Callable[[Rule, ValidationContext], list[Issue]]] = {
    "completeness": check_completeness,
    "conflicts": check_conflicts,
    "quality": check_quality,
}


def validate(
    text: str, ctx: ValidationContext, categories: Sequence[Category] = CATEGORIES
) -> Report:
    """Run the chosen checks. If the text cannot be read, only the syntax errors come back,
    because the other checks need a parsed rule."""
    rule, syntax_issues = check_syntax(text)
    if rule is None:
        return Report(errors=syntax_issues, checks_run=["syntax"])

    issues: list[Issue] = list(syntax_issues) if "syntax" in categories else []
    ran: list[str] = ["syntax"] if "syntax" in categories else []
    for category in CATEGORIES:
        check = _CHECKS.get(category)
        if check is not None and category in categories:
            issues += check(rule, ctx)
            ran.append(category)
    return Report(
        errors=[i for i in issues if i.severity == "error"],
        warnings=[i for i in issues if i.severity == "warning"],
        checks_run=ran,
    )
