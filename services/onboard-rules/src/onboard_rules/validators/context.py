"""What the validators need from outside the rule: the fact catalog and the other rules.

The validators never read a database or call a service. The caller loads the catalog and the other
rules (for example from `rule_versions.content_json`) and passes them in.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Protocol

from rule_schema import Rule


class FactCatalog(Protocol):
    """The registry of facts a rule may read and outcomes it may set.

    The real source is the fact-catalog service (WI-11). Anything with these methods fits.
    """

    def has_fact(self, name: str) -> bool: ...

    def has_outcome(self, name: str) -> bool: ...

    def label(self, name: str) -> str | None:
        """The business label of a fact or outcome (used to match example-table columns)."""
        ...

    def check_value(self, name: str, text: str) -> str | None:
        """None when `text` is a valid value for the fact or outcome `name`, otherwise a plain
        sentence saying what is wrong. A catalog that does not know types returns None."""
        ...

    def collected(self, name: str) -> bool | None:
        """Whether OnBoard collects the fact at intake; None when the catalog does not say."""
        ...


class StaticCatalog:
    """An in-memory catalog: `{name: label}` for facts and for outcomes. Knows no types."""

    def __init__(self, facts: Mapping[str, str], outcomes: Mapping[str, str]) -> None:
        self._facts = dict(facts)
        self._outcomes = dict(outcomes)

    def has_fact(self, name: str) -> bool:
        return name in self._facts

    def has_outcome(self, name: str) -> bool:
        return name in self._outcomes

    def label(self, name: str) -> str | None:
        return self._facts.get(name) or self._outcomes.get(name)

    def check_value(self, name: str, text: str) -> str | None:
        return None

    def collected(self, name: str) -> bool | None:
        return None


@dataclass
class ValidationContext:
    """`other_rules`: every other rule and list, by id. `stored`: the approved copy of this rule
    (by id), used to spot an edited read-only copy."""

    catalog: FactCatalog
    other_rules: Mapping[str, Rule] = field(default_factory=dict)
    stored: Mapping[str, Rule] = field(default_factory=dict)
