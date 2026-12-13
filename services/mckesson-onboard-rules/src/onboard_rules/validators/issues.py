"""What a validator returns: issues (errors block, warnings advise) and the report that groups them.

`Issue.to_dict()` has the same keys as the rule API's `IssueOut` (severity, category, message,
section, rule_id), so the validators can be wired behind `/rules/validate*` without reshaping.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Literal

Severity = Literal["error", "warning"]
Category = Literal["syntax", "completeness", "conflicts", "quality"]

CATEGORIES: tuple[Category, ...] = ("syntax", "completeness", "conflicts", "quality")


@dataclass(frozen=True)
class Issue:
    severity: Severity
    category: Category
    message: str
    section: str = "header"
    rule_id: str = ""

    def to_dict(self) -> dict[str, str]:
        return asdict(self)


@dataclass(frozen=True)
class Report:
    """The outcome of `validate`. Errors block submitting; warnings do not."""

    errors: list[Issue] = field(default_factory=list)
    warnings: list[Issue] = field(default_factory=list)
    checks_run: list[str] = field(default_factory=list)

    @property
    def valid(self) -> bool:
        return not self.errors

    def to_dict(self) -> dict[str, object]:
        return {
            "valid": self.valid,
            "errors": [i.to_dict() for i in self.errors],
            "warnings": [i.to_dict() for i in self.warnings],
            "checks_run": list(self.checks_run),
        }
