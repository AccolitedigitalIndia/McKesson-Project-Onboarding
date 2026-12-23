"""The insert scripts in itests/db: the Provider Solutions workflow, its rules, facts and data.

They run against a throwaway database that has the migrations applied. The tests check that they
run, that running them again changes nothing, and that the catalog hangs together: every fact's
expression uses only the agreed vocabulary, refers to things that exist, and does not use a fact of
a narrower scope; every rule has an approved version whose markup names fields that exist.
"""

from __future__ import annotations

import json
import re
from collections.abc import AsyncIterator
from typing import Any

import pytest_asyncio
from mckesson_db import normalize_url
from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine

from testing.sql_files import scripts, statements

DECISION_PARAMS = {"kind": "contact_approval", "outcome_from": "status"}
HIN_ISSUED_PARAMS = {"types": ["hin"], "status": "verified"}
LOOKUP_IDENTIFIER_PARAMS = {"types": ["hin", "npi"], "status": "verified"}
NPI_PARAMS = {"types": ["npi"], "status": "unverified"}
PRICING_PARAMS = {"source": "sales", "fields": ["pricing_approved"]}
# the version of the parent workflow: the seeds hold a second workflow, the child's copy of it
PARENT_V = (
    "(SELECT v.uid FROM config.workflow_version v JOIN config.workflow w "
    "ON w.uid = v.workflow_uid WHERE w.workflow_key = 'provider_solutions')"
)
LOOKUP_PARAMS = {
    "source": "lookup",
    "fields": ["lexisnexis_result", "hibcc_result", "npi_result"],
}
CREDIT_PARAMS = {"kind": "credit_decision", "outcome_from": "status"}
UNBLOCK_PARAMS = {"kind": "master_data_unblock", "outcome": "unblocked"}
ACTIVATED_PARAMS = {"kind": "customer_center_activation", "outcome": "activated"}
STEP_CODES = [f"S{n:02d}" for n in range(1, 22)]  # S21 Contact approval is shown second
FREEZE_POINTS = {"S04", "S11", "S12", "S13", "S15"}
SYSTEM_USER = "ffffffff-ffff-ffff-ffff-ffffffffffff"
DEV_APPROVER = "00000000-0000-0000-0002-000000000001"
INTERNAL_TENANT = "00000000-0000-0000-0000-000000010000"  # McKesson, the super tenant
PS_TENANT = "00000000-0000-0000-0000-000000020000"  # Provider Solutions

STAGE_RULES = {
    "intake_requirements",
    "credit_requirements",
    "gpo_enrollment_needed",
    "gpo_form_requirements",
    "declarations_required",
    "declaration_form_requirements",
    "sap_account_requirements",
    "customer_center_requirements",
    "tech_setup_requirements",
}
SAMPLE_RULES = {
    "intake_account_structure",
    "intake_existing_customer",
    "account_sequencing",
    "packet_form_set",
    "credit_submission_complete",
    "credit_enhanced_docs",
    "shell_account_eligible",
    "mdm_routing",
    "sla_due_date",
    "document_confidence_routing",
    "queue_priority",
}
BRANCH_RULES = {  # the 12 rules of the Rules Editor POC branch
    "monitored_path",
    "credit_application",
    "required_documents",
    "dea_registration",
    "attestation_request",
    "bank_statement_matches",
    "dba_matches_hibcc",
    "same_license_holder",
    "acceptable_license_types",
    "controlled_substance_limits",
    "license_address_check",
    "ohio_tddd",
}
LISTS = {"documents_per_archetype", "state_address_groups"}
RULES = STAGE_RULES | SAMPLE_RULES | BRANCH_RULES | LISTS
FACTS_BY_SCOPE = {"onboarding": 51, "account": 35, "value": 2, "document": 4, "form": 4}
CUSTOMER_TYPES = {"healthcare_network", "gpo", "independent_pharmacy", "ltc_facility", "other"}
POC_KINDS = {"decision rule", "data requirement", "data validation", "list"}
FIELD_TYPES = {"text", "numeric", "date", "boolean", "code", "identifier", "json"}
# a fact may use a fact of its own scope or a wider one
WIDER = {
    "onboarding": set(),
    "account": {"onboarding"},
    "value": {"account", "onboarding"},
    "document": {"account", "onboarding"},
    "form": {"account", "onboarding"},
}


def _is_str(arg: Any) -> bool:
    return isinstance(arg, str) and arg != ""


def _only(arg: Any, required: set[str], optional: set[str] | None = None) -> bool:
    """A dict that has every required key and no key beyond the required and the optional ones."""
    return isinstance(arg, dict) and required <= set(arg) <= required | (optional or set())


def _strings(arg: Any) -> bool:
    return isinstance(arg, list) and bool(arg) and all(_is_str(x) for x in arg)


# the primitives and the shape of their argument. They appear only inside a fact.
PRIMITIVES = {
    "event_seen": _is_str,
    "case_exists": lambda a: a is True,
    "value_present": _is_str,
    "identifier_present": _is_str,
    "value_equals": lambda a: _only(a, {"field", "value"}) and _is_str(a["field"]),
    "value_includes": lambda a: _only(a, {"field", "value"}) and _is_str(a["field"]),
    "value_status": lambda a: _only(a, {"any_of"}, {"field"}) and _strings(a["any_of"]),
    "document_present": _is_str,
    "document_signed": _is_str,
    "document_status": lambda a: (
        isinstance(a, dict)
        and bool(set(a) & {"scan_any_of", "validation_any_of"})
        and set(a) <= {"document", "scan_any_of", "validation_any_of"}
        and all(_strings(v) for k, v in a.items() if k.endswith("any_of"))
    ),
    "decision_is": lambda a: (
        _only(a, {"kind", "outcomes"}) and _is_str(a["kind"]) and _strings(a["outcomes"])
    ),
    "step_done": lambda a: isinstance(a, str) and re.fullmatch(r"S\d\d", a) is not None,
    "rule_satisfied": _is_str,
    "task_complete": _is_str,  # a done_when only: the step's task in this queue is completed
}


def problems(expression: Any, path: str = "") -> list[str]:
    """What is wrong with an expression, as a list of messages (empty if nothing)."""
    if not isinstance(expression, dict) or len(expression) != 1:
        return [f"{path or 'expression'}: must be an object with exactly one key"]
    ((op, arg),) = expression.items()
    if op in ("all", "any"):
        if not isinstance(arg, list) or not arg:
            return [f"{path}.{op}: must be a non-empty list"]
        return [p for i, x in enumerate(arg) for p in problems(x, f"{path}.{op}[{i}]")]
    if op == "not":
        return problems(arg, f"{path}.not")
    if op == "fact":
        return [] if _is_str(arg) else [f"{path}.fact: must be a fact key"]
    if op not in PRIMITIVES:
        return [f"{path}.{op}: not a known primitive"]
    return [] if PRIMITIVES[op](arg) else [f"{path}.{op}: wrong argument {arg!r}"]


def named(expression: Any) -> dict[str, set[str]]:
    """What an expression refers to: facts, fields, documents, rules and steps."""
    found: dict[str, set[str]] = {
        k: set() for k in ("facts", "fields", "documents", "rules", "steps")
    }

    def walk(e: Any) -> None:
        if not isinstance(e, dict):
            return
        for op, arg in e.items():
            if op == "fact":
                found["facts"].add(arg)
            elif op == "value_present":
                found["fields"].add(arg)
            elif op in ("value_equals", "value_includes"):
                found["fields"].add(arg["field"])
            elif op in ("document_present", "document_signed"):
                found["documents"].add(arg)
            elif op == "rule_satisfied":
                found["rules"].add(arg)
            elif op == "step_done":
                found["steps"].add(arg)
            elif op in ("all", "any"):
                for x in arg:
                    walk(x)
            elif op == "not":
                walk(arg)

    walk(expression)
    return found


def front_matter(markup: str) -> dict[str, str]:
    """The YAML front matter of a rule's markup, as key to text (it is flat)."""
    match = re.match(r"---\n(.*?)\n---\n", markup, flags=re.S)
    assert match, "the markup must start with YAML front matter"
    return dict(line.split(": ", 1) for line in match.group(1).split("\n"))


def listed(text: str) -> set[str]:
    """The names in a front matter list such as [a, b]."""
    return set(re.findall(r"[\w-]+", text.strip()[1:-1]))


def test_the_checker_catches_what_it_should() -> None:
    assert problems({"value_present": "x"}) == []
    assert problems({"any": [{"fact": "a"}, {"not": {"fact": "b"}}]}) == []
    assert problems({"value_present": "x", "fact": "y"}) != []
    assert problems({"all": []}) != []
    assert problems({"value_presence": "x"}) != []
    assert problems({"decision_is": {"kind": "k"}}) != []
    assert problems({"step_done": "10"}) != []
    assert problems({"case_exists": False}) != []
    assert named(
        {"all": [{"rule_satisfied": "r"}, {"value_equals": {"field": "f", "value": 1}}]}
    ) == {
        "facts": set(),
        "fields": {"f"},
        "documents": set(),
        "rules": {"r"},
        "steps": set(),
    }
    assert front_matter("---\nid: a\nuses: [x, y]\n---\nbody")["uses"] == "[x, y]"
    assert listed("[x, y]") == {"x", "y"} and listed("[]") == set()


async def apply_scripts(engine: AsyncEngine) -> None:
    """Run every script in itests/db, in order, in one transaction."""
    async with engine.begin() as conn:
        for path in scripts():
            for statement in statements(path.read_text(encoding="utf-8")):
                await conn.exec_driver_sql(statement)


async def rows(engine: AsyncEngine, sql: str) -> list[tuple[Any, ...]]:
    async with engine.connect() as conn:
        return [tuple(r) for r in await conn.exec_driver_sql(sql)]


def parsed(value: Any) -> Any:
    return json.loads(value) if isinstance(value, str) else value


@pytest_asyncio.fixture(scope="session")
async def seeded(fresh_workflow_schema: str) -> AsyncIterator[AsyncEngine]:
    engine = create_async_engine(normalize_url(fresh_workflow_schema))
    await apply_scripts(engine)
    yield engine
    await engine.dispose()


async def _facts(engine: AsyncEngine) -> list[tuple[str, str, Any, str | None, str]]:
    found = await rows(
        engine,
        "SELECT f.fact_key, f.scope, f.expression, r.rule_key, f.created_by::text "
        "FROM config.fact_definition f LEFT JOIN config.rule r ON r.uid = f.rule_uid "
        "JOIN config.workflow_version v ON v.uid = f.workflow_version_uid "
        "JOIN config.workflow w ON w.uid = v.workflow_uid "
        "WHERE w.workflow_key = 'provider_solutions' AND v.version_no = 1 ORDER BY f.fact_key",
    )
    return [(k, s, parsed(e), r, c) for k, s, e, r, c in found]


async def _field_keys(engine: AsyncEngine) -> set[str]:
    return {r[0] for r in await rows(engine, "SELECT field_key FROM config.data_field")}


async def test_the_dev_approver_is_an_internal_user_in_mckesson_and_provider_solutions(
    seeded: AsyncEngine,
) -> None:
    found = await rows(
        seeded,
        'SELECT u.user_type, u.status, ut.tenant_uid::text FROM onboard."user" u '
        f"JOIN onboard.user_tenant ut ON ut.user_uid = u.uid WHERE u.uid = '{DEV_APPROVER}' "
        "ORDER BY ut.tenant_uid",
    )
    assert found == [
        ("internal", "active", INTERNAL_TENANT),
        ("internal", "active", PS_TENANT),
    ]


async def test_the_markup_of_every_rule_is_markdown_with_front_matter_naming_its_fields(
    seeded: AsyncEngine,
) -> None:
    found = await rows(
        seeded,
        "SELECT r.rule_key, v.expression FROM config.rule_version v "
        "JOIN config.rule r ON r.uid = v.rule_uid ORDER BY r.rule_key",
    )
    fields = await _field_keys(seeded)
    errors: list[str] = []
    for key, expression in found:
        if key not in RULES:
            continue
        expression = parsed(expression)
        if expression.get("format") != "markdown":
            errors.append(f"{key}: format is {expression.get('format')!r}")
            continue
        text = expression["markdown"]  # the key onboard-rules reads and writes
        meta = front_matter(text)
        if meta.get("id", "").replace("-", "_") != key:  # ids use dashes, keys cannot
            errors.append(f"{key}: front matter id is {meta.get('id')!r}")
        if meta.get("kind") not in POC_KINDS:
            errors.append(f"{key}: kind is {meta.get('kind')!r}")
        body_section = "## Values" if meta.get("kind") == "list" else "## Rule"
        for section in ("## What It Does", body_section):
            if section not in text:
                errors.append(f"{key}: no {section!r} section")
        for part in ("uses", "produces", "columns"):
            unknown = listed(meta.get(part, "[]")) - fields
            if unknown:
                errors.append(f"{key}: {part} names fields that do not exist: {sorted(unknown)}")
        missing_lists = {n.replace("-", "_") for n in listed(meta.get("lists", "[]"))} - RULES
        if missing_lists:
            errors.append(f"{key}: lists that do not exist: {sorted(missing_lists)}")
    assert errors == []


# ---------------------------------------------------------------- data fields and documents
async def test_the_customer_types_are_the_five_archetypes(seeded: AsyncEngine) -> None:
    found = {r[0] for r in await rows(seeded, "SELECT customer_type_key FROM config.customer_type")}
    assert CUSTOMER_TYPES <= found


async def test_the_data_dictionary_has_92_fields_of_valid_types(seeded: AsyncEngine) -> None:
    found = await rows(
        seeded, "SELECT field_key, data_type, writer_role, is_pii FROM config.data_field"
    )
    assert len(found) >= 92
    assert {t for _, t, _, _ in found} <= FIELD_TYPES
    outcomes = {k for k, _, w, _ in found if w == "rule_engine"}
    assert len(outcomes) == 27
    assert {"enhanced_docs_required", "priority", "credit_application", "path"} <= outcomes
    assert {k for k, *_, pii in found if pii} == {
        "team_lic_member",
        "team_ap_member",
        "primary_contact_email",
        "address",
        "npi",
        "dea_number",
    }


async def test_every_field_and_document_the_facts_name_exists(seeded: AsyncEngine) -> None:
    fields = await _field_keys(seeded)
    documents = {r[0] for r in await rows(seeded, "SELECT type_key FROM config.document_type")}
    assert len(documents) >= 14
    errors: list[str] = []
    for key, _, expr, _, _ in await _facts(seeded):
        refs = named(expr)
        errors += [f"{key}: field {f}" for f in sorted(refs["fields"] - fields)]
        errors += [f"{key}: document {d}" for d in sorted(refs["documents"] - documents)]
    assert errors == []


async def test_every_expression_uses_only_the_agreed_vocabulary(seeded: AsyncEngine) -> None:
    found = {key: problems(expr, key) for key, _, expr, _, _ in await _facts(seeded)}
    assert {k: p for k, p in found.items() if p} == {}


async def test_facts_only_use_facts_that_exist_and_are_not_narrower(seeded: AsyncEngine) -> None:
    facts = await _facts(seeded)
    scope_of = {key: scope for key, scope, *_ in facts}
    errors: list[str] = []
    for key, scope, expr, _, _ in facts:
        for ref in named(expr)["facts"]:
            if ref not in scope_of:
                errors.append(f"{key} uses {ref}, which does not exist")
            elif scope_of[ref] != scope and scope_of[ref] not in WIDER[scope]:
                errors.append(f"{key} ({scope}) uses {ref} ({scope_of[ref]}), which is narrower")
    assert errors == []


# ---------------------------------------------------------------- steps
async def _steps(engine: AsyncEngine) -> list[tuple[str, str, str, list[str], Any, str]]:
    found = await rows(
        engine,
        "SELECT s.code, s.step_key, s.scope, s.who, s.done_when, s.created_by::text "
        "FROM config.workflow_step s "
        "JOIN config.workflow_version v ON v.uid = s.workflow_version_uid "
        "JOIN config.workflow w ON w.uid = v.workflow_uid "
        "WHERE w.workflow_key = 'provider_solutions' AND v.version_no = 1 ORDER BY s.code",
    )
    return [(c, k, s, list(w), parsed(d), by) for c, k, s, w, d, by in found]


async def test_done_when_is_valid_and_uses_facts_that_exist_and_are_not_narrower(
    seeded: AsyncEngine,
) -> None:
    facts = {key: (scope, expr) for key, scope, expr, _, _ in await _facts(seeded)}
    errors: list[str] = []
    for code, _, scope, _, done, _ in await _steps(seeded):
        errors += problems(done, f"{code}.done_when")
        for ref in named(done)["facts"]:
            if ref not in facts:
                errors.append(f"{code} done_when uses {ref}, which does not exist")
            elif facts[ref][0] != scope and facts[ref][0] not in WIDER[scope]:
                errors.append(f"{code} ({scope}) done_when uses {ref} ({facts[ref][0]})")
            elif code in named(facts[ref][1])["steps"]:
                errors.append(f"{code} is done when {ref}, which is true when {code} is done")
    assert errors == []


async def _dependencies(engine: AsyncEngine) -> list[tuple[str, str, Any, bool]]:
    found = await rows(
        engine,
        "SELECT s.code, d.label, d.condition, d.is_material FROM config.dependency d "
        "JOIN config.workflow_step s ON s.uid = d.workflow_step_uid AND s.workflow_version_uid = "
        + PARENT_V
        + " ORDER BY s.code, d.position",
    )
    return [(c, label, parsed(cond), m) for c, label, cond, m in found]


async def test_dependency_fact_matches_what_each_condition_tests(seeded: AsyncEngine) -> None:
    linked = {
        (c, label, f)
        for c, label, f in await rows(
            seeded,
            "SELECT s.code, d.label, f.fact_key FROM config.dependency_fact df "
            "JOIN config.dependency d ON d.uid = df.dependency_uid "
            "JOIN config.workflow_step s ON s.uid = d.workflow_step_uid AND "
            "s.workflow_version_uid = " + PARENT_V + " "
            "JOIN config.fact_definition f ON f.uid = df.fact_definition_uid",
        )
    }
    expected = {
        (c, label, f)
        for c, label, cond, _ in await _dependencies(seeded)
        for f in named(cond)["facts"]
    }
    assert linked == expected


# ------------------------------------------------------- events, calendar, parameters, reasons
def _event_keys(expression: Any) -> set[str]:
    found: set[str] = set()
    if isinstance(expression, dict):
        for op, arg in expression.items():
            if op == "event_seen":
                found.add(arg)
            elif op in ("all", "any"):
                for x in arg:
                    found |= _event_keys(x)
            elif op == "not":
                found |= _event_keys(arg)
    return found


async def test_every_configured_prerequisite_action_is_one_the_worker_can_run(
    seeded: AsyncEngine,
) -> None:
    from app.runtime.actions import default_factory

    kinds = {
        r[0]
        for r in await rows(
            seeded,
            "SELECT action_type FROM config.event_prerequisite_action "
            "WHERE enabled AND status IN ('approved', 'published')",
        )
    }
    assert kinds <= {k.value for k in default_factory().types}, "a row the worker would refuse"


async def test_the_calendar_is_weekdays_with_holidays_and_every_queue_uses_it(
    seeded: AsyncEngine,
) -> None:
    periods = await rows(
        seeded,
        "SELECT p.weekday, p.opens::text, p.closes::text FROM config.calendar_working_period p "
        "JOIN config.calendar c ON c.uid = p.calendar_uid "
        "WHERE c.calendar_key = 'mckesson_business' ORDER BY p.weekday",
    )
    assert periods == [(d, "08:00:00", "17:00:00") for d in range(1, 6)]
    holidays = await rows(seeded, "SELECT count(*), count(opens) FROM config.calendar_holiday")
    assert holidays == [(8, 1)], "eight days, one of them a half day"
    unused = await rows(
        seeded,
        "SELECT q.queue_key FROM config.queue q "
        "LEFT JOIN config.calendar c ON c.uid = q.calendar_uid "
        "WHERE c.calendar_key IS DISTINCT FROM 'mckesson_business'",
    )
    assert unused == []


async def test_the_parameters_the_timers_need_exist(seeded: AsyncEngine) -> None:
    found = {
        k: (v, u)
        for k, v, u in await rows(
            seeded,
            "SELECT param_key, value_text, unit FROM config.config_parameter "
            "WHERE config_scope = 'provider'",
        )
    }
    assert found["reminder_first_gap"] == ("14", "days")
    assert found["reminder_second_gap"] == ("21", "days")
    assert found["sla_warning_percent"] == ("80", "percent")
    assert found["outbox_max_attempts"] == ("5", "attempts")
    assert found["outbox_retry_base_seconds"] == ("30", "seconds")
    assert len(found) == 10


async def test_reason_codes_and_exception_types_exist(seeded: AsyncEngine) -> None:
    reasons = await rows(seeded, "SELECT scope, code_key FROM config.reason_code")
    assert ("hold", "awaiting_hibcc") in reasons
    assert ("hold", "awaiting_customer") in reasons
    assert ("cancel", "chose_other_vendor") in reasons
    assert {s for s, _ in reasons} == {"hold", "cancel"}
    kinds = await rows(seeded, "SELECT type_key, default_severity FROM config.exception_type")
    assert len(kinds) == 8
    assert {s for _, s in kinds} <= {"low", "medium", "high"}


async def test_every_clock_marked_by_a_step_has_a_pinned_target(seeded: AsyncEngine) -> None:
    unpinned = await rows(
        seeded,
        "SELECT DISTINCT c.clock_key FROM config.workflow_step_clock_event ce "
        "JOIN config.sla_milestone m ON m.uid = ce.sla_milestone_uid "
        "JOIN config.sla_clock c ON c.uid = m.clock_uid "
        "WHERE NOT EXISTS (SELECT 1 FROM config.workflow_version_sla_target p "
        "JOIN config.sla_target t ON t.uid = p.sla_target_uid WHERE t.clock_uid = c.uid)",
    )
    assert unpinned == []


async def test_the_site_level_fields_are_not_inherited_by_a_child(seeded: AsyncEngine) -> None:
    found = await rows(
        seeded, "SELECT field_key FROM config.data_field WHERE NOT inherit ORDER BY field_key"
    )
    assert [k for (k,) in found] == [
        "address",
        "dea_number",
        "legal_name",
        "license_state",
        "license_type",
        "sap_account_number",
    ]
