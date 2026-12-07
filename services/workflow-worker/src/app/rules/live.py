"""The live rules: the facts that name a rule are answered by the pinned rule version.

The rules and facts are those of the Model design tab of ``Event_Driven_Workflow_Model.html``: nine
facts of kind ``rule``, each answered by one rule, and the rule ``required_documents``, which gives
the documents a step asks for. The rule text is the version the onboarding's snapshot pins
(``snapshot.rule_versions``), run by the rule engine (``rule-engine/live``). Nothing is read from a
table, so the controller stays a pure function of the snapshot, the state and ``now``.

How each fact is answered (the shape the tab gives):

==============================  ===========================================================
rule                            the fact is true when the rule's answer is ``decided`` and
==============================  ===========================================================
the 7 requirement rules         every Required value is present and validated (passed or
                                resolved), every Required document is validated, and every
                                Required signed form is signed. ``intake_requirements`` also
                                needs the documents of ``required_documents``. "None" in
                                Required values says no value is required.
``gpo_enrollment_needed``       GPO enrollment required is yes
``declarations_required``       it gave a Declaration decision (the rule has an answer)
``required_documents``          it lists at least one document (as the mock does)
==============================  ===========================================================

Fail closed: a rule that is not pinned, cannot be read, lacks a fact it needs (any status but
``decided``), or names a field or document the snapshot does not have, gives false. Any other
pinned rule (the sample and POC rules) is not run and gives false, as with ``NoRules``.

``LiveRules`` is made once, at start-up; ``bind(snapshot, now)`` gives the evaluator for one
evaluation. The compiled rules are kept per set of pins, because an approved rule version never
changes. One evaluation asks the same rule many times (``derive_steps`` builds a context per pass),
so the answers are kept for the state they were worked out for.

ADR-0005: ids, rule keys, versions and statuses are logged, never a fact value (license and DEA
numbers, names and addresses are among them).
"""

from __future__ import annotations

import os
import sys
import time
from collections.abc import Mapping
from datetime import datetime
from pathlib import Path
from typing import Any

from onboard_logging import get_logger
from wf_engine import documents as wf_documents
from wf_engine.snapshot.models import Snapshot
from wf_engine.state.models import OnboardingState

from app.rules.facts import label_key, rule_inputs

log = get_logger(__name__)

REQUIREMENT_RULES = frozenset(
    {
        "intake_requirements",
        "credit_requirements",
        "gpo_form_requirements",
        "declaration_form_requirements",
        "sap_account_requirements",
        "customer_center_requirements",
        "tech_setup_requirements",
    }
)
GPO_ENROLLMENT = "gpo_enrollment_needed"
DECLARATIONS = "declarations_required"
REQUIRED_DOCUMENTS = "required_documents"
LIVE_RULES = REQUIREMENT_RULES | {GPO_ENROLLMENT, DECLARATIONS, REQUIRED_DOCUMENTS}
# A requirement rule that also needs the documents another rule lists: S06 asks for the documents
# of required_documents, and intake is complete only when they are in.
DOCUMENTS_FROM: Mapping[str, str] = {"intake_requirements": REQUIRED_DOCUMENTS}

DECIDED = "decided"
VALIDATED = ("passed", "resolved")
NOTHING = "None"  # in Required values: the rule says no value is required

# The engine lives in rule-engine/ (package ``live``), outside this service. In a repository
# checkout it is found from here; WORKER_RULE_ENGINE_PATH points elsewhere.
_DEFAULT_ENGINE = Path(__file__).resolve().parents[5] / "rule-engine"


def _engine() -> Any:
    path = os.environ.get("WORKER_RULE_ENGINE_PATH") or str(_DEFAULT_ENGINE)
    if path not in sys.path:
        sys.path.insert(0, path)
    from live import engine

    return engine


def rule_text(expression: Mapping[str, Any]) -> str | None:
    """The markup of a rule version. ``rule_version.expression`` has one shape, the one the rule
    service writes (``services/onboard-rules``, ``expression_of``) and the seed copies:
    ``{"markdown": ..., "parsed": ..., "state": ..., "effective_date": ..., ...}``."""
    text = expression.get("markdown")
    return text if isinstance(text, str) and text else None


def rule_texts(snapshot: Snapshot) -> dict[str, str]:
    """The markup of every pinned rule and list, by rule key, and also by the rule id.

    The rule key uses underscores (``documents_per_archetype``, ``config.rule.rule_key``); the
    markup the rule editor writes names a rule or a list by its id, with hyphens
    (``lists: [documents-per-archetype]``). The engine looks a list up by the name the markup
    gives, so each rule is found under both spellings.
    """
    texts: dict[str, str] = {}
    for pin in snapshot.rule_versions:
        text = rule_text(pin.expression)
        if text is not None:
            texts[pin.rule] = text
            texts.setdefault(pin.rule.replace("_", "-"), text)
    return texts


class LiveRules:
    """The provider: compiles the pinned rules of a snapshot once, and binds them per evaluation.

    Unbound it answers like ``NoRules`` (nothing is satisfied): it does not know which snapshot
    is meant.
    """

    def __init__(self) -> None:
        self._engine = _engine()
        self._sets: dict[frozenset[tuple[str, int]], Any] = {}
        self._reported: set[tuple[str, int, str]] = set()

    def bind(self, snapshot: Snapshot, now: datetime) -> BoundLiveRules:
        return BoundLiveRules(self, snapshot, now)

    def satisfied(self, rule_key: str, state: OnboardingState) -> bool:
        return False

    def documents(self, rule_key: str, state: OnboardingState) -> tuple[str, ...]:
        return ()

    def rule_set(self, snapshot: Snapshot) -> Any:
        pins = frozenset((p.rule, p.version) for p in snapshot.rule_versions)
        found = self._sets.get(pins)
        if found is None:
            started = time.perf_counter()
            texts = rule_texts(snapshot)
            source = f"snapshot {snapshot.workflow_key} v{snapshot.version_no}"
            found = self._engine.RuleSet(texts, source)
            self._sets[pins] = found
            log.info(
                "rule_set_loaded",
                workflow_key=snapshot.workflow_key,
                version_no=snapshot.version_no,
                rules=len({p.rule for p in snapshot.rule_versions}),
                duration_ms=round((time.perf_counter() - started) * 1000),
            )
        return found

    def report(self, rule_key: str, version: int, status: str, reason: str | None) -> None:
        """A rule that did not decide, logged once per rule version and status."""
        key = (rule_key, version, status)
        if key in self._reported:
            return
        self._reported.add(key)
        log.warning(
            "rule_evaluation_failed",
            rule_key=rule_key,
            rule_version=version,
            status=status,
            reason=reason,
        )


class BoundLiveRules:
    """The live rules for one evaluation: one snapshot, one ``now``."""

    def __init__(self, provider: LiveRules, snapshot: Snapshot, now: datetime) -> None:
        self._provider = provider
        self._snapshot = snapshot
        self._now = now
        self._versions = {p.rule: p.version for p in snapshot.rule_versions}
        self._fields = {f.field_key for f in snapshot.data_fields}
        self._document_types = set(snapshot.document_types)
        self._state: OnboardingState | None = None
        self._answers: dict[str, dict[str, Any] | None] = {}

    # ------------------------------------------------------------------ RuleEvaluator

    def satisfied(self, rule_key: str, state: OnboardingState) -> bool:
        if rule_key not in LIVE_RULES:
            return False
        answer = self._answer(rule_key, state)
        if answer is None or answer.get("status") != DECIDED:
            return False
        outputs: Mapping[str, Any] = answer.get("outputs") or {}
        if rule_key == GPO_ENROLLMENT:
            return outputs.get("gpo_enrollment_required") is True
        if rule_key == DECLARATIONS:
            return bool(outputs.get("declaration_decision"))
        if rule_key == REQUIRED_DOCUMENTS:
            return self.documents(rule_key, state) != ()
        return self._requirements_met(rule_key, outputs, state)

    def documents(self, rule_key: str, state: OnboardingState) -> tuple[str, ...]:
        """The documents ``required_documents`` lists. Also when it decided without every fact:
        asking for a document it already knows is right, and a later requirement reopens the
        intake."""
        if rule_key != REQUIRED_DOCUMENTS:
            return ()
        answer = self._answer(rule_key, state)
        if answer is None or answer.get("status") not in (DECIDED, "decided_without_all_facts"):
            return ()
        keys = self._keys(rule_key, (answer.get("outputs") or {}).get("required_documents"))
        if keys is None or not keys <= self._document_types:
            self._report(rule_key, "unknown_document", None)
            return ()
        return tuple(sorted(keys))

    # ------------------------------------------------------------------ answers

    def _answer(self, rule_key: str, state: OnboardingState) -> dict[str, Any] | None:
        """The engine's answer for the rule, worked out once for this state."""
        if state is not self._state:
            self._state, self._answers = state, {}
        if rule_key not in self._answers:
            self._answers[rule_key] = self._run(rule_key, state)
        return self._answers[rule_key]

    def _run(self, rule_key: str, state: OnboardingState) -> dict[str, Any] | None:
        if rule_key not in self._versions:
            self._report(rule_key, "not_pinned", None)
            return None
        engine = self._provider._engine
        try:
            rs = self._provider.rule_set(self._snapshot)
            rule = rs.rule(rule_key)
            answer: dict[str, Any] = engine.evaluate(
                rule_key, rule_inputs(rule.uses, state, self._now), rs
            )
        except Exception:  # noqa: BLE001 - a rule the engine cannot read is false (fail closed)
            log.error(
                "rule_evaluation_errored",
                rule_key=rule_key,
                rule_version=self._versions.get(rule_key),
                exc_info=True,
            )
            return None
        if answer.get("status") != DECIDED:
            self._report(rule_key, str(answer.get("status")), answer.get("reason"))
        return answer

    def _requirements_met(
        self, rule_key: str, outputs: Mapping[str, Any], state: OnboardingState
    ) -> bool:
        values = self._keys(rule_key, outputs.get("required_values"), skip=NOTHING)
        docs = self._keys(rule_key, outputs.get("required_documents"))
        signed = self._keys(rule_key, outputs.get("required_signed_forms"))
        if values is None or docs is None or signed is None:
            return False
        if not values <= self._fields or not (docs | signed) <= self._document_types:
            self._report(rule_key, "unknown_field_or_document", None)
            return False
        if rule_key in DOCUMENTS_FROM:
            other = DOCUMENTS_FROM[rule_key]
            if self._answer(other, state) is None or not self.satisfied(other, state):
                return False
            docs |= set(self.documents(other, state))
        return (
            all(
                state.values.get(k) is not None and state.value_statuses.get(k) in VALIDATED
                for k in values
            )
            and all(
                wf_documents.stage(state.documents.get(k)) == wf_documents.VERIFIED for k in docs
            )
            and all(k in state.documents and state.documents[k].signed for k in signed)
        )

    def _keys(self, rule_key: str, labels: Any, skip: str | None = None) -> set[str] | None:
        """The keys of an outcome's labels; None (not met) when the outcome is not a list."""
        if labels is None:
            return set()
        if not isinstance(labels, list):
            self._report(rule_key, "unexpected_outcome", None)
            return None
        return {label_key(str(label)) for label in labels if label != skip}

    def _report(self, rule_key: str, status: str, reason: str | None) -> None:
        self._provider.report(rule_key, self._versions.get(rule_key, 0), status, reason)
