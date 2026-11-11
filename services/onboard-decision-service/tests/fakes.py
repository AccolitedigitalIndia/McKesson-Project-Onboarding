"""In-process stand-ins for onboard-rules and the fact catalog, plus sample rule text.

Rules use the shared step grammar (packages/python/rule-schema/GRAMMAR.md); a step must
be on one line, so some rule text lines are long.
"""
# ruff: noqa: E501

from __future__ import annotations

from collections.abc import Iterable
from datetime import date

from app.clients.rules import RuleVersion
from app.errors import RuleNotFound, UnknownFacts

CREDIT_V1 = """---
id: credit-docs
name: Enhanced credit documentation
kind: decision rule
owner: Credit
version: 1
effective: 2026-01-01
uses: [est_drug_spend]
produces: [enhanced_docs_required]
---

## What It Does

Decides whether a customer needs the heavier credit documentation path.

## Rule

1. If est_drug_spend is above $300,000, then set enhanced_docs_required to yes.
2. Otherwise, set enhanced_docs_required to no.

## Examples

| Example | Spend | Result |
| --- | --- | --- |
| Small | $80K | no |

## Notes
"""

# Same rule, a later version with a lower threshold.
CREDIT_V2 = (
    CREDIT_V1.replace("version: 1", "version: 2")
    .replace("effective: 2026-01-01", "effective: 2026-06-01")
    .replace("$300,000", "$250,000")
)

# Needs a value the business has not confirmed yet.
UNCONFIRMED = CREDIT_V1.replace("$300,000", "[$250K or $300K, to be confirmed]")

STRUCTURE = """---
id: account-structure
name: Account structure
kind: decision rule
owner: Ops
version: 1
effective: 2026-01-01
uses: [location_count, existing_parent_account]
produces: [account_request_type, bulk_upload]
---

## What It Does

Decides how a customer is entered.

## Rule

1. If existing_parent_account is yes, then set account_request_type to child_only.
2. If existing_parent_account is no and location_count is 1, then set account_request_type to parent_only.
3. If existing_parent_account is no and location_count is above 1, then set account_request_type to parent_plus_child.
4. If location_count is above 3, then set bulk_upload to yes.
5. Otherwise, set bulk_upload to no.

## Examples

| Example | Locations | Parent | Type | Bulk |
| --- | --- | --- | --- | --- |
| One | 1 | No | parent_only | No |

## Notes
"""

FAKE_FACTS = frozenset(
    {"est_drug_spend", "location_count", "existing_parent_account", "existing_customer"}
)

FAKE_RULES: dict[str, list[RuleVersion]] = {
    "credit-docs": [
        RuleVersion("credit-docs", 1, date(2026, 1, 1), CREDIT_V1),
        RuleVersion("credit-docs", 2, date(2026, 6, 1), CREDIT_V2),
    ],
    "account-structure": [RuleVersion("account-structure", 1, date(2026, 1, 1), STRUCTURE)],
    "open-rule": [RuleVersion("open-rule", 1, date(2026, 1, 1), UNCONFIRMED)],
    "garbled": [RuleVersion("garbled", 1, date(2026, 1, 1), "this is not a rule")],
}


class FakeRulesClient:
    def __init__(self, rules: dict[str, list[RuleVersion]]) -> None:
        self._rules = rules

    async def approved_versions(self, rule_id: str) -> list[RuleVersion]:
        if rule_id not in self._rules:
            raise RuleNotFound(f"Rule '{rule_id}' does not exist.", rule_id=rule_id)
        return self._rules[rule_id]


class FakeCatalogClient:
    def __init__(self, facts: frozenset[str]) -> None:
        self._facts = facts

    async def fact_names(self) -> frozenset[str]:
        return self._facts

    async def require_known(self, names: Iterable[str]) -> None:
        unknown = sorted(set(names) - self._facts)
        if unknown:
            raise UnknownFacts(
                "not in the fact catalog: " + ", ".join(unknown), unknown_facts=unknown
            )
