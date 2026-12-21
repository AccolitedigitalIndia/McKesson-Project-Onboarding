"""The rule engine behind the controller's ``RuleEvaluator`` (``WORKER_RULES=engine``).

LOCAL DEVELOPMENT ONLY. It runs the real engine (``rule-engine/live``) on the seed rules in
``services/mckesson-onboard-rules``, so a developer can see which rule decided what for an
onboarding as it moves. It is not the production design (``docs/workflow-runner-credit-intake-rules-
integration-plan.md``, Phase 1): that builds the rule set from the rules the workflow pinned in its
snapshot, which no workflow does yet. Because it reads the seed files and not approved versions,
``config.py`` refuses this mode outside ``ENVIRONMENT=local``.

* A rule the engine has answers from the engine, by the rule's real statements. Only status
  ``decided`` counts as an answer: a rule that lacked a fact, or could not be read, is not
  satisfied (never a guess).
* A rule the engine does not have (``credit_requirements``, ``sap_account_requirements``...) falls
  back to ``MockRules``, so a workflow that waits on it still runs. ``answered_by`` says which.

Nothing here logs a fact value (ADR-0005): rule key, version, status and counts only.
"""

from __future__ import annotations

import json
import sys
import time
from decimal import Decimal
from pathlib import Path
from typing import Any

from mckesson_logging import get_logger
from workflow_engine import documents as wf_documents
from workflow_engine.state.models import OnboardingState

from app.rules.mock import MOCKED_RULES, MockRules

log = get_logger(__name__)

# The customer type the case holds -> the label the rule catalog's ``archetype`` fact takes.
ARCHETYPE_LABELS = {
    "healthcare_network": "Healthcare network",
    "gpo": "GPO",
    "independent_pharmacy": "Independent pharmacy",
    "ltc_facility": "LTC facility",
    "other": "Other",
}
# The documents are keyed by type; a rule's ``required_documents`` outcome gives labels.
DOCUMENT_TYPE_BY_LABEL = {
    "W-9": "w_9",
    "Bank statement": "bank_statement",
    "Credit application": "credit_application",
    "State license copy": "state_license_copy",
    "DEA registration copy": "dea_registration_copy",
    "TDDD license": "tddd_license",
    "TDDD exemption": "tddd_exemption",
    "Attestation letter": "attestation_letter",
}
# A data field the workflow holds under another name than the catalog fact.
FACT_FROM_FIELD = {"est_drug_spend": "annual_spend"}
CACHE_LIMIT = 64


class EngineNotAvailable(RuntimeError):
    """The ``rule-engine`` folder or one of its libraries is missing: not a full repo checkout."""


def _load_engine() -> Any:
    """Import ``live.engine``. It is not an installed package (plan Phase 1 packages it), so the
    checkout's ``rule-engine`` folder is put on ``sys.path`` first, like ``app/__init__.py`` does
    for the logging package."""
    here = Path(__file__).resolve()
    for parent in here.parents:
        candidate = parent / "rule-engine"
        if (candidate / "live" / "engine.py").is_file():
            if str(candidate) not in sys.path:
                # append, not insert: ``live`` must not shadow an installed module
                sys.path.append(str(candidate))
            break
    else:
        raise EngineNotAvailable("the rule-engine folder is not in this checkout")
    try:
        from live import engine  # type: ignore[import-not-found]
    except ImportError as exc:  # common-expression-language / pyyaml not installed
        raise EngineNotAvailable(
            f"the rule engine could not be imported ({exc.name}): "
            "run `poetry install --with engine` here"
        ) from exc
    return engine


def _is_no_answer(value: Any) -> bool:
    """False, None, an empty list or an empty string. A number (``0``) is an answer: ``0 == False``
    in Python, so this tests by identity and by type, not by ``in (False, ...)``."""
    if value is None or value is False:
        return True
    if isinstance(value, (list, tuple, dict, str)):
        return len(value) == 0
    return False


def _plain_number(value: Any) -> Any:
    if isinstance(value, Decimal):
        return int(value) if value == value.to_integral_value() else float(value)
    return value


class EngineRules(MockRules):
    """``RuleEvaluator`` answered by the rule engine, with ``MockRules`` for the rules it lacks."""

    def __init__(self, engine: Any = None, rule_set: Any = None) -> None:
        self._engine = engine or _load_engine()
        self._rs = rule_set or self._engine.RuleSet.from_seed()
        self._cache: dict[str, dict[str, Any]] = {}

    # ----- the facts -------------------------------------------------------------------------

    def facts_for(self, state: OnboardingState) -> tuple[dict[str, Any], list[str]]:
        """The catalog facts the case gives, and the names it could not use (never the values).

        Only what the catalog reads is sent, one fact at a time, so a value it cannot read drops
        that one fact and leaves the rest (``typed_facts`` would refuse the whole call).
        """
        candidates: dict[str, Any] = {}
        label = ARCHETYPE_LABELS.get(str(state.attributes.get("customer_type")))
        if label:
            candidates["archetype"] = label
        for key, value in state.values.items():
            name = FACT_FROM_FIELD.get(key, key)
            if value is None or value == "" or name in candidates:
                continue
            candidates[name] = _plain_number(value)
        catalog = self._rs.catalog
        facts: dict[str, Any] = {}
        dropped: list[str] = []
        for name, value in candidates.items():
            if catalog.entry(name) is None:
                continue  # a data field no rule reads: not a problem
            typed, problems = self._engine.typed_facts({name: value}, catalog)
            if problems:
                dropped.append(name)
            else:
                facts.update(typed)
        return facts, sorted(dropped)

    # ----- the engine ------------------------------------------------------------------------

    def evaluate_all(self, state: OnboardingState) -> dict[str, Any]:
        """Every rule against the case, in dependency order. Computed once per distinct set of facts
        (the controller asks many times per evaluation)."""
        facts, dropped = self.facts_for(state)
        key = json.dumps([facts, dropped], sort_keys=True, default=str)
        cached = self._cache.get(key)
        if cached is not None:
            return cached
        started = time.perf_counter()
        case = self._engine.evaluate_case(facts, self._rs)
        result = {
            "facts": {k: self._engine._plain(v) for k, v in facts.items()},
            "facts_dropped": dropped,
            "order": case.get("order", []),
            "rules": case.get("rules", []),
        }
        for rule in result["rules"]:
            log.info(
                "rule_evaluated",
                rule=rule["rule_id"],
                rule_version=rule.get("rule_version"),
                status=rule["status"],
                missing_facts=len(rule.get("missing_facts_that_could_change_this", [])),
            )
        log.info(
            "rules_evaluated",
            rules=len(result["rules"]),
            facts=len(facts),
            duration_ms=round((time.perf_counter() - started) * 1000),
        )
        if len(self._cache) >= CACHE_LIMIT:
            self._cache.clear()
        self._cache[key] = result
        return result

    def result_for(self, rule_key: str, state: OnboardingState) -> dict[str, Any] | None:
        """The engine's result for a workflow rule key (``required_documents``), or None when the
        engine has no such rule. Rule ids use dashes, workflow keys underscores."""
        rule_id = rule_key.replace("_", "-")
        for rule in self.evaluate_all(state)["rules"]:
            if rule["rule_id"] == rule_id:
                found: dict[str, Any] = rule
                return found
        return None

    def what_if(
        self, state: OnboardingState, customer_type: str | None, values: dict[str, Any]
    ) -> OnboardingState:
        """The case's state with some facts replaced: for the simulator (nothing saved)."""
        attributes = dict(state.attributes)
        if customer_type:
            attributes["customer_type"] = customer_type
        merged = dict(state.values)
        for key, value in values.items():
            if value is None or value == "":
                merged.pop(key, None)  # cleared: the fact is not known
            else:
                merged[key] = value
        return OnboardingState(attributes=attributes, values=merged)

    def why_documents(self, state: OnboardingState) -> list[dict[str, Any]]:
        """Each document the ``required_documents`` rule asks for, and the statement that asked."""
        result = self.result_for("required_documents", state)
        if result is None or result["status"] != "decided":
            return []
        statements = {s["statement"]: s["text"] for s in result.get("decided_by", [])}
        sources = result.get("value_sources", {}).get("required_documents", {})
        return [
            {
                "type_key": DOCUMENT_TYPE_BY_LABEL.get(label),
                "label": label,
                "rule": result["rule_id"],
                "statement": sources.get(label),
                "why": statements.get(sources.get(label), ""),
            }
            for label in result.get("outputs", {}).get("required_documents", [])
        ]

    def required_documents_for(self, state: OnboardingState) -> tuple[str, ...]:
        """What the engine asks this case for (the mock's list when the engine lacks the rule)."""
        return self.documents("required_documents", state)

    def has_rule(self, rule_key: str) -> bool:
        return rule_key.replace("_", "-") in self._rs.runnable_ids()

    def answered_by(self, rule_key: str) -> str:
        if self.has_rule(rule_key):
            return "engine"
        return "mock" if rule_key in MOCKED_RULES else "none"

    # ----- RuleEvaluator ---------------------------------------------------------------------

    def satisfied(self, rule_key: str, state: OnboardingState) -> bool:
        if rule_key == "intake_requirements" and self.has_rule("required_documents"):
            # judged against the documents the engine asks for, not the mock table's list
            needed = self.required_documents_for(state)
            return bool(needed) and all(
                wf_documents.stage(state.documents.get(key)) == wf_documents.VERIFIED
                for key in needed
            )
        if not self.has_rule(rule_key):
            return super().satisfied(rule_key, state)
        result = self.result_for(rule_key, state)
        if result is None or result["status"] != "decided":
            return False  # needs_facts, cannot_run, no_statement_applied...: not an answer
        return any(not _is_no_answer(v) for v in result.get("outputs", {}).values())

    def documents(self, rule_key: str, state: OnboardingState) -> tuple[str, ...]:
        if not self.has_rule(rule_key):
            return super().documents(rule_key, state)
        result = self.result_for(rule_key, state)
        if result is None or result["status"] != "decided":
            return ()
        labels = result.get("outputs", {}).get("required_documents") or []
        return tuple(DOCUMENT_TYPE_BY_LABEL[x] for x in labels if x in DOCUMENT_TYPE_BY_LABEL)
