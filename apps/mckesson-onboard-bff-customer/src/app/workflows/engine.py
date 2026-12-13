"""Hybrid rules engine — per-customer / per-archetype resolution.

Pure-function entry point that combines the deterministic resolution layer
into one place: required fields + required documents (from archetypes.json),
preselected requirements (from archetypes.default_requirements), validation
exceptions (from runtime.resolve against verify_customer_data.md), and an
aggregate confidence reading (from rules.confidence).

No LLM calls. Callers that detect exceptions can route them to
runtime.evaluate_exception() themselves.

B1.6's /onboarding/* routes are the first real consumer; B1.5 ships this
module + tests with no route wiring.

SECURITY: the field map this module builds for `runtime.resolve()` carries
raw regulatory identifiers (tax_id, dea, npi, gln, hin, state_license_number)
because the deterministic regex validators need them. That dict must NOT be
reused as `WorkflowContext.fields` when calling `runtime.evaluate_exception()`
— `runtime._build_context_prompt` json-dumps `fields` into the LLM system
prompt, which would leak PII to Claude. Callers routing exceptions through
the LLM must pass the dict through `sanitize_fields_for_llm()` first; that
mirrors the presence-list pattern in `routes/intake.py:_sanitize_for_llm`.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from app.data.fixtures import load_archetypes, load_requirements
from app.rules.confidence import BrokerStatusBundle, compute_confidence
from app.workflows.registry import load_workflow
from app.workflows.runtime import ExceptionState, WorkflowContext, resolve
from shared_api.schemas import (
    ArchetypeEnum,
    ClassificationConfidence,
    CustomerProfile,
    RequirementsConfigItem,
)

_VERIFY_WORKFLOW_NAME = "verify_customer_data"

# PII-bearing fields whose values must not reach the LLM. Two flavors:
# regulatory identifiers (compliance-sensitive — tax_id, DEA, NPI, GLN, HIN,
# state license) and direct contact channels (email, contact_email — directly
# identifying a person). The deterministic resolve() path needs them raw to
# validate format regexes; the evaluate_exception path only needs to know
# which were populated.
#
# Kept in sync with the same set in `routes/intake.py:_sanitize_for_llm` — a
# future refactor can DRY these into a shared module, but the duplication is
# intentional today so each call site carries the security note adjacent to
# its own code.
_LLM_SENSITIVE_FIELDS: frozenset[str] = frozenset(
    {
        "tax_id",
        "dea",
        "npi",
        "gln",
        "hin",
        "state_license_number",
        "email",
        "contact_email",
    }
)


def sanitize_fields_for_llm(fields: Mapping[str, Any]) -> dict[str, Any]:
    """Return an LLM-safe view of `fields`: identifier values stripped, replaced
    by an `identifiers_present` list naming which sensitive fields were
    populated.

    Use this before passing `fields` into `WorkflowContext` for any
    `runtime.evaluate_exception()` call. Mirrors `routes/intake.py`'s
    pattern so the LLM sees consistent shapes across entry points.
    """
    safe: dict[str, Any] = {k: v for k, v in fields.items() if k not in _LLM_SENSITIVE_FIELDS}
    safe["identifiers_present"] = sorted(
        k
        for k, v in fields.items()
        if k in _LLM_SENSITIVE_FIELDS and v is not None and str(v).strip()
    )
    return safe


@dataclass(frozen=True)
class EngineResult:
    """Snapshot of the engine's per-customer / per-archetype resolution.

    All collection fields are immutable so callers that mutate get a
    TypeError, mirroring the read-only contract of `app.data.fixtures`.
    """

    archetype: ArchetypeEnum
    required_fields: frozenset[str]
    required_documents: frozenset[str]
    preselected_items: tuple[str, ...]
    requirements: tuple[RequirementsConfigItem, ...]
    validation_exceptions: tuple[ExceptionState, ...]
    confidence: ClassificationConfidence
    completion: bool


def resolve_for_customer(
    customer: CustomerProfile,
    archetype: ArchetypeEnum,
    *,
    fields_override: Mapping[str, Any] | None = None,
    classifier_confidence: ClassificationConfidence = ClassificationConfidence.high,
    broker_status: BrokerStatusBundle | None = None,
) -> EngineResult:
    """Pure-function resolution for `customer` against `archetype`.

    Args:
        customer: The CustomerProfile to evaluate.
        archetype: The asserted archetype (from classification or caller intent).
        fields_override: Optional overrides applied on top of the customer's
            fields — used by callers and tests that want to evaluate "what
            would the engine say if this field were missing/changed?". Keys
            are workflow field names (snake_case, matching
            verify_customer_data.md).
        classifier_confidence: Confidence the caller already has in the
            archetype assertion. Defaults to `high` because passing an
            archetype implies the caller has decided. /intake/classify
            and B1.6 callers should pass through whatever the classifier
            returned so a `medium`/`low` upstream signal isn't laundered.
        broker_status: Optional broker results bundle. B1.5 callers pass
            None; B1.7+ wires the bundle once /verifications integrates
            with the broker endpoints.

    Returns:
        EngineResult with required-fields/documents sets, ordered
        requirements list, validation exceptions filtered to the
        archetype's actual required fields (plus all format errors),
        aggregate confidence, and a completion flag.
    """
    fields = _flatten_customer_fields(customer)
    if fields_override:
        fields.update(fields_override)
    return _resolve(
        archetype,
        fields,
        classifier_confidence=classifier_confidence,
        broker_status=broker_status,
    )


def resolve_for_fields(
    archetype: ArchetypeEnum,
    fields: Mapping[str, Any],
    *,
    classifier_confidence: ClassificationConfidence = ClassificationConfidence.high,
    broker_status: BrokerStatusBundle | None = None,
) -> EngineResult:
    """Pure-function resolution against a flat field map.

    Counterpart to `resolve_for_customer` for callers that don't have a
    full `CustomerProfile` — most notably `POST /onboarding/save`, where
    the only data the engine has access to is the in-memory session
    draft accumulated by `state_machine.record_field()`.

    Keys must be workflow field names (snake_case, matching
    `verify_customer_data.md`) — the same vocabulary
    `_flatten_customer_fields` produces. Anything outside that vocabulary
    is ignored by the workflow, so passing extras is safe but doesn't
    feed the engine.
    """
    return _resolve(
        archetype,
        dict(fields),
        classifier_confidence=classifier_confidence,
        broker_status=broker_status,
    )


def _resolve(
    archetype: ArchetypeEnum,
    fields: dict[str, Any],
    *,
    classifier_confidence: ClassificationConfidence,
    broker_status: BrokerStatusBundle | None,
) -> EngineResult:
    """Inner body shared by `resolve_for_customer` and `resolve_for_fields`.

    Both public entry points converge here once they've produced the flat
    field dict — the customer-flattening step is the only thing they
    don't share. Keeps required-fields/documents/exceptions/confidence
    in one place so the two surfaces can't drift.
    """
    archetype_def = _archetype_def(archetype)
    required_fields = frozenset(archetype_def.required_fields)
    required_documents = frozenset(archetype_def.required_documents)
    preselected_items = tuple(archetype_def.default_requirements)

    requirements = _filter_and_order_requirements(archetype, preselected_items)

    workflow_def = load_workflow(_VERIFY_WORKFLOW_NAME)
    context = WorkflowContext(fields=fields, metadata={"archetype": archetype.value})
    raw = resolve(context, workflow_def)

    exceptions = _filter_exceptions_to_archetype(raw.exceptions, required_fields)
    confidence = compute_confidence(
        classifier_confidence,
        exceptions,
        broker_status=broker_status,
    )
    completion = len(exceptions) == 0

    return EngineResult(
        archetype=archetype,
        required_fields=required_fields,
        required_documents=required_documents,
        preselected_items=preselected_items,
        requirements=requirements,
        validation_exceptions=tuple(exceptions),
        confidence=confidence,
        completion=completion,
    )


def _archetype_def(archetype: ArchetypeEnum) -> Any:
    """Look up the ArchetypeDefinition for `archetype`.

    Raises KeyError if the archetype is missing from archetypes.json —
    that's a fixture-integrity bug, not a runtime concern, so a hard
    failure is the right signal.
    """
    for arch in load_archetypes():
        if arch.id == archetype:
            return arch
    raise KeyError(f"Archetype '{archetype.value}' not found in archetypes.json")


def _filter_and_order_requirements(
    archetype: ArchetypeEnum, default_sequence: tuple[str, ...]
) -> tuple[RequirementsConfigItem, ...]:
    """Filter requirements to those that apply to `archetype`, ordered with
    the archetype's `default_requirements` sequence first.

    Mirrors the logic in `routes/requirements.py` so that route's
    deferred refactor (B1.6) becomes a one-line swap rather than a
    behavior change. Drift between the two copies is caught by
    `test_routes_requirements.py` plus `test_engine.py` running
    against the same fixtures.
    """
    items = [item for item in load_requirements() if archetype in item.applies_to_archetypes]
    order = {item_id: i for i, item_id in enumerate(default_sequence)}
    preselected = sorted(
        (it for it in items if it.id in order),
        key=lambda it: order[it.id],
    )
    remainder = sorted(
        (it for it in items if it.id not in order),
        key=lambda it: it.id,
    )
    return tuple(it.model_copy(deep=True) for it in (*preselected, *remainder))


def _flatten_customer_fields(customer: CustomerProfile) -> dict[str, Any]:
    """Flatten a CustomerProfile into the field names verify_customer_data.md
    expects (snake_case, matches the workflow Markdown).

    Uses the first contact for contact_* fields. The workflow definition
    treats contact_* as singular — the customer model allows multiple
    contacts, so picking the first is a deliberate simplification for
    the PoC. H1: this becomes "the primary contact" once the data model
    distinguishes roles more strictly.
    """
    bi = customer.business_info
    addr = customer.legal_address
    contact = customer.contacts[0] if customer.contacts else None

    fields: dict[str, Any] = {
        "legal_name": bi.legal_name,
        "dba": bi.dba,
        "tax_id": bi.tax_id,
        "npi": bi.npi,
        "dea": bi.dea,
        "gln": bi.gln,
        "hin": bi.hin,
        "state_license_number": bi.state_license_number,
        "state_license_expiry": bi.state_license_expiry,
        "address_line_1": addr.line_1,
        "address_line_2": addr.line_2,
        "city": addr.city,
        "state": addr.state,
        "zip": addr.zip,
        "phone": _primary_phone(customer),
        "email": _primary_email(customer),
    }
    if contact is not None:
        fields.update(
            {
                "contact_first_name": contact.first_name,
                "contact_last_name": contact.last_name,
                "contact_title": contact.title,
                "contact_phone": contact.phone,
                "contact_email": str(contact.email) if contact.email is not None else None,
            }
        )
    return fields


def _primary_phone(customer: CustomerProfile) -> str | None:
    """Best-effort lookup for the customer's primary phone — first contact."""
    for c in customer.contacts:
        phone: str | None = c.phone
        if phone:
            return phone
    return None


def _primary_email(customer: CustomerProfile) -> str | None:
    for c in customer.contacts:
        if c.email is not None:
            return str(c.email)
    return None


def _filter_exceptions_to_archetype(
    exceptions: list[ExceptionState], required_fields: frozenset[str]
) -> list[ExceptionState]:
    """Drop `missing_required_field` exceptions for fields the archetype
    doesn't actually require.

    `runtime.resolve()` reads required fields from the workflow Markdown
    verbatim — the parser strips conditional clauses (per
    `markdown_parser._parse_required_fields`), so an
    independent_pharmacy customer otherwise gets spurious GLN/HIN
    exceptions. Format errors (`invalid_format`, `invalid_rule`) pass
    through regardless: a malformed value is a problem whether the
    archetype required the field or not.
    """
    out: list[ExceptionState] = []
    for exc in exceptions:
        if exc.exception_type == "missing_required_field":
            if exc.field in required_fields:
                out.append(exc)
            continue
        out.append(exc)
    return out
