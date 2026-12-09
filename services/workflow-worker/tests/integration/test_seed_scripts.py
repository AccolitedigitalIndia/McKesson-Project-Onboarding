"""The insert scripts in int-test/db: the Provider Solutions workflow, its rules, facts and data.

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

import pytest
import pytest_asyncio
from mckesson_db import normalize_url
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine
from wf_engine.snapshot import parse_snapshot

from tests.sql_files import SCRIPTS_DIR, scripts, statements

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
RULE_SERVICE_KEYS = (
    "markdown",
    "parsed",
    "poc_kind",
    "state",
    "effective_date",
    "author",
    "approver",
    "comment",
    "submit_reason",
    "review_comment",
)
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
    """Run every script in int-test/db, in order, in one transaction."""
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


# ---------------------------------------------------------------- workflow, users, rules
async def test_the_workflow_has_a_draft_first_version_written_by_the_system_user(
    seeded: AsyncEngine,
) -> None:
    found = await rows(
        seeded,
        "SELECT w.config_scope, v.version_no, v.status, v.created_by::text, w.created_by::text "
        "FROM config.workflow w JOIN config.workflow_version v ON v.workflow_uid = w.uid "
        "WHERE w.workflow_key = 'provider_solutions'",
    )
    assert found == [("provider", 1, "draft", SYSTEM_USER, SYSTEM_USER)]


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


async def test_the_34_rules_and_lists_exist(seeded: AsyncEngine) -> None:
    found = {
        key: kind for key, kind in await rows(seeded, "SELECT rule_key, kind FROM config.rule")
    }
    assert RULES <= set(found)
    assert {found[key] for key in RULES} <= {"decision", "condition", "calculation"}
    assert (len(STAGE_RULES), len(SAMPLE_RULES), len(BRANCH_RULES), len(LISTS)) == (9, 11, 12, 2)


async def test_every_rule_has_one_approved_version_by_someone_other_than_the_author(
    seeded: AsyncEngine,
) -> None:
    found = await rows(
        seeded,
        "SELECT r.rule_key, v.version_no, v.status, v.approved_by::text, v.created_by::text, "
        "v.approved_at IS NOT NULL FROM config.rule_version v "
        "JOIN config.rule r ON r.uid = v.rule_uid",
    )
    ours = [f for f in found if f[0] in RULES]
    # version 1 of every rule, and version 2 of the stage-catalog rules (drafts of 8 December 2026)
    assert sorted((f[0], f[1]) for f in ours) == sorted(
        [(key, 1) for key in RULES] + [(key, 2) for key in STAGE_RULES]
    )
    assert {(f[2], f[3], f[4], f[5]) for f in ours} == {
        ("approved", DEV_APPROVER, SYSTEM_USER, True)
    }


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
        # the shape the rule service writes (services/onboard-rules, expression_of)
        missing = sorted(set(RULE_SERVICE_KEYS) - set(expression))
        if missing or not isinstance(expression.get("markdown"), str):
            errors.append(f"{key}: expression lacks {missing or ['markdown']}")
            continue
        if expression["state"] != "approved" or expression["effective_date"] is None:
            errors.append(
                f"{key}: state {expression['state']!r}, effective {expression['effective_date']!r}"
            )
        text = expression["markdown"]
        meta = front_matter(text)
        rule_id = key.replace("_", "-")  # the rule editor's id: hyphens; the key: underscores
        if meta.get("id") != rule_id:
            errors.append(f"{key}: front matter id is {meta.get('id')!r}")
        if expression["parsed"].get("id") != rule_id or expression["poc_kind"] != meta.get("kind"):
            errors.append(f"{key}: parsed header does not match the markup")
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
        missing_lists = {x.replace("-", "_") for x in listed(meta.get("lists", "[]"))} - RULES
        if missing_lists:
            errors.append(f"{key}: lists that do not exist: {sorted(missing_lists)}")
    assert errors == []


async def test_an_approved_rule_version_cannot_be_changed(seeded: AsyncEngine) -> None:
    async with seeded.connect() as conn:
        with pytest.raises(DBAPIError, match="approved"):
            await conn.exec_driver_sql(
                "UPDATE config.rule_version SET expression = '{}'::jsonb "
                "WHERE rule_uid = "
                "(SELECT uid FROM config.rule WHERE rule_key = 'credit_enhanced_docs')"
            )
        await conn.rollback()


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
    assert len(outcomes) == 31
    assert {"required_values", "required_signed_forms", "gpo_enrollment_required"} <= outcomes
    assert {"enhanced_docs_required", "priority", "credit_application", "path"} <= outcomes
    assert {k for k, *_, pii in found if pii} == {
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


# ---------------------------------------------------------------- facts
async def test_there_are_96_facts_with_the_designed_scopes(seeded: AsyncEngine) -> None:
    facts = await _facts(seeded)
    assert len(facts) == 96
    by_scope: dict[str, int] = {}
    for _, scope, *_rest in facts:
        by_scope[scope] = by_scope.get(scope, 0) + 1
    assert by_scope == FACTS_BY_SCOPE


async def test_every_fact_was_written_by_the_system_user(seeded: AsyncEngine) -> None:
    assert {c for *_, c in await _facts(seeded)} == {SYSTEM_USER}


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


async def test_step_done_names_one_of_the_twenty_steps(seeded: AsyncEngine) -> None:
    steps = {s for _, _, expr, _, _ in await _facts(seeded) for s in named(expr)["steps"]}
    assert steps and steps <= {f"S{n:02d}" for n in range(1, 21)}


async def test_a_fact_is_linked_to_the_rule_its_expression_names(seeded: AsyncEngine) -> None:
    facts = await _facts(seeded)
    errors = []
    for key, _, expr, linked, _ in facts:
        names = named(expr)["rules"]
        if names != ({linked} if linked else set()):
            errors.append(f"{key}: expression names {sorted(names)}, linked rule is {linked!r}")
    assert errors == []
    assert {r for *_, r, _ in facts if r} == RULES - LISTS, "every rule but a list has a fact"


# ---------------------------------------------------------------- running again
async def test_running_the_scripts_again_changes_nothing_and_restores_an_edited_draft(
    seeded: AsyncEngine,
) -> None:
    before = await _facts(seeded)
    async with seeded.begin() as conn:
        await conn.exec_driver_sql(
            "UPDATE config.fact_definition SET label = 'edited by hand', "
            "expression = '{\"case_exists\": true}'::jsonb WHERE fact_key = 'account_number_exists'"
        )
        await conn.exec_driver_sql(
            "UPDATE config.data_field SET label = 'edited' WHERE field_key = 'priority'"
        )
    await apply_scripts(seeded)
    assert await _facts(seeded) == before
    counts = await rows(
        seeded,
        "SELECT (SELECT count(*) FROM config.workflow), "
        "(SELECT count(*) FROM config.workflow_version), "
        "(SELECT count(*) FROM config.rule_version), "
        "(SELECT count(*) FROM onboard.\"user\" WHERE email = 'dev.approver@example.invalid')",
    )
    assert counts == [(2, 2, 43, 1)], "the parent workflow and the child's copy"
    label = await rows(
        seeded,
        "SELECT label FROM config.fact_definition WHERE fact_key = 'account_number_exists' "
        "AND workflow_version_uid = " + PARENT_V,
    )
    assert label == [("The SAP account number has come back",)]
    priority = await rows(
        seeded, "SELECT label FROM config.data_field WHERE field_key = 'priority'"
    )
    assert priority == [("Priority: high or normal",)]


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


async def test_there_are_21_steps_s01_to_s21(seeded: AsyncEngine) -> None:
    steps = await _steps(seeded)
    assert [s[0] for s in steps] == STEP_CODES
    assert {s[5] for s in steps} == {SYSTEM_USER}
    assert all(s[3] for s in steps), "every step says who does the work"
    assert {s[2] for s in steps} == {"onboarding", "account", "value", "document", "form"}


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


async def test_every_step_but_pricing_has_a_dependency_that_uses_facts_it_may_use(
    seeded: AsyncEngine,
) -> None:
    scopes = {code: scope for code, _, scope, *_ in await _steps(seeded)}
    facts = {key: scope for key, scope, *_ in await _facts(seeded)}
    deps = await _dependencies(seeded)
    assert {c for c, *_ in deps} == set(STEP_CODES) - {"S14"}
    errors: list[str] = []
    for code, label, cond, _ in deps:
        errors += problems(cond, f"{code}.{label}")
        for ref in named(cond)["facts"]:
            if ref not in facts:
                errors.append(f"{code} {label}: {ref} does not exist")
            elif facts[ref] != scopes[code] and facts[ref] not in WIDER[scopes[code]]:
                errors.append(f"{code} {label}: {ref} ({facts[ref]}) is narrower than the step")
    assert errors == []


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


async def test_the_catalog_start_and_done_facts_are_what_the_steps_use(
    seeded: AsyncEngine,
) -> None:
    deps = await _dependencies(seeded)
    used = {f for _, _, cond, _ in deps for f in named(cond)["facts"]}
    assert {"launch_confirmed", "credit_info_complete", "hin_present", "account_unblocked"} <= used
    done = {c: named(d)["facts"] for c, _, _, _, d, _ in await _steps(seeded)}
    assert done["S13"] == {"declaration_form_signed", "manufacturer_response_captured"}
    # S10 and S15 queue their task and notice when they start, so they are done once their start
    # inputs are in (not when the person completes the task, and not on their own result fact)
    assert done["S10"] == {"credit_info_complete", "credit_application_signed"}
    assert done["S15"] == {
        "account_values_validated",
        "credit_approved",
        "pricing_approved",
        "hin_present",
    }


async def test_the_five_freeze_points_freeze_their_inputs(seeded: AsyncEngine) -> None:
    found = await rows(
        seeded,
        "SELECT s.code, c.freezes_inputs, c.freeze_note IS NOT NULL, c.response_automated, "
        "c.response_with_person, c.response_committed FROM config.change_response c "
        "JOIN config.workflow_step s ON s.uid = c.workflow_step_uid",
    )
    assert {code for code, frozen, *_ in found if frozen} == FREEZE_POINTS
    assert all(note for _, frozen, note, *_ in found if frozen)
    assert {tuple(r[3:]) for r in found} == {("rerun", "flag_person", "raise_change")}
    material = {c for c, _, _, m in await _dependencies(seeded) if m}
    assert {code for code, *_ in found} == material | FREEZE_POINTS


async def test_s13_has_an_expiry_of_30_days_on_the_signed_form(seeded: AsyncEngine) -> None:
    found = await rows(
        seeded,
        "SELECT s.code, d.label, d.is_material, e.max_age::text, e.on_expiry, dt.type_key "
        "FROM config.expiry_rule e JOIN config.dependency d ON d.uid = e.dependency_uid "
        "JOIN config.workflow_step s ON s.uid = d.workflow_step_uid AND "
        "s.workflow_version_uid = " + PARENT_V + " "
        "JOIN config.document_type dt ON dt.uid = e.counts_from_document_type_uid",
    )
    assert found == [
        (
            "S13",
            "The declaration information is validated",
            True,
            "30 days",
            "resign",
            "declaration_form",
        )
    ]


async def test_every_action_has_the_target_its_type_needs_and_a_valid_condition(
    seeded: AsyncEngine,
) -> None:
    facts = {key for key, *_ in await _facts(seeded)}
    found = await rows(
        seeded,
        "SELECT s.code, a.position, a.fires_when, a.action_type, q.queue_key, "
        "ad.adapter_key || '.' || o.operation_key, t.template_key, au.audience_key, a.params "
        "FROM config.workflow_step_action a "
        "JOIN config.workflow_step s ON s.uid = a.workflow_step_uid AND "
        "s.workflow_version_uid = " + PARENT_V + " "
        "LEFT JOIN config.queue q ON q.uid = a.queue_uid "
        "LEFT JOIN config.adapter_operation o ON o.uid = a.adapter_operation_uid "
        "LEFT JOIN config.adapter ad ON ad.uid = o.adapter_uid "
        "LEFT JOIN config.notification_template t ON t.uid = a.notification_template_uid "
        "LEFT JOIN config.notification_audience au ON au.uid = a.notification_audience_uid "
        "ORDER BY s.code, a.position",
    )
    assert len(found) == 52
    errors: list[str] = []
    for code, position, _, kind, queue, operation, template, audience, params in found:
        where = f"{code}#{position}"
        target = {
            "create_task": queue,
            "call_adapter": operation,
            "send_notice": template,
            "invite_user": "the primary contact",  # it names nobody: the sender finds them
            "create_credit_application": "salesforce",  # mock senders: no target of their own
            "send_credit_package": "the credit team",
            "schedule_event": parsed(params).get("event"),  # the event it asks for
        }[kind]
        if not target:
            errors.append(f"{where}: a {kind} without its target")
        if kind == "send_notice" and not audience:
            errors.append(f"{where}: a notice without an audience")
        for key in ("only_if", "when"):
            condition = parsed(params).get(key)
            if condition is not None:
                errors += problems(condition, f"{where}.{key}")
                errors += [f"{where}: {f}" for f in sorted(named(condition)["facts"] - facts)]
    assert errors == []
    assert {c for c, *_ in found} == set(STEP_CODES) - {"S14"}


async def test_s11_sends_the_approval_to_the_customer_and_the_denial_to_sales(
    seeded: AsyncEngine,
) -> None:
    found = await rows(
        seeded,
        "SELECT t.template_key, au.audience_key, a.params FROM config.workflow_step_action a "
        "JOIN config.workflow_step s ON s.uid = a.workflow_step_uid AND "
        "s.workflow_version_uid = " + PARENT_V + " "
        "JOIN config.notification_template t ON t.uid = a.notification_template_uid "
        "JOIN config.notification_audience au ON au.uid = a.notification_audience_uid "
        "WHERE s.code = 'S11' ORDER BY a.position",
    )
    assert [(t, a) for t, a, _ in found] == [
        ("credit_approved_customer", "customer"),
        ("credit_denied_sales", "sales"),
    ]
    assert parsed(found[0][2]) == {"only_if": {"fact": "credit_approved"}}
    assert parsed(found[1][2]) == {"only_if": {"not": {"fact": "credit_approved"}}}


async def test_the_reference_data_for_the_actions_exists(seeded: AsyncEngine) -> None:
    counts = await rows(
        seeded,
        "SELECT (SELECT count(*) FROM config.queue), (SELECT count(*) FROM config.adapter), "
        "(SELECT count(*) FROM config.adapter_operation), "
        "(SELECT count(*) FROM config.notification_template), "
        "(SELECT count(*) FROM config.notification_audience)",
    )
    assert counts == [(11, 9, 19, 9, 5)], "the onboard adapter has eight operations"


async def test_a_step_part_edited_by_hand_is_restored_by_running_again(
    seeded: AsyncEngine,
) -> None:
    async with seeded.begin() as conn:
        await conn.exec_driver_sql(
            "UPDATE config.dependency SET is_material = NOT is_material, "
            "condition = '{\"fact\": \"x\"}'::jsonb WHERE label = 'Credit approved'"
        )
        await conn.exec_driver_sql(
            "UPDATE config.workflow_step_action SET params = '{\"x\": 1}'::jsonb "
            "WHERE position = 2 AND action_type = 'send_notice'"
        )
        await conn.exec_driver_sql(
            "DELETE FROM config.dependency_fact WHERE uid IN "
            "(SELECT uid FROM config.dependency_fact LIMIT 3)"
        )
    assert ("S15", "Credit approved", {"fact": "x"}, False) in await _dependencies(seeded)
    await apply_scripts(seeded)
    assert ("S15", "Credit approved", {"fact": "credit_approved"}, True) in await _dependencies(
        seeded
    )
    counts = await rows(
        seeded,
        "SELECT (SELECT count(*) FROM config.workflow_step), "
        "(SELECT count(*) FROM config.dependency), "
        "(SELECT count(*) FROM config.dependency_fact), "
        "(SELECT count(*) FROM config.workflow_step_action), "
        "(SELECT count(*) FROM config.change_response), (SELECT count(*) FROM config.expiry_rule)",
    )
    assert counts == [(42, 66, 70, 96, 24, 2)], "twice: the child copies the parent, minus S01's 8"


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


async def test_there_are_50_events_and_the_ones_facts_name_exist(seeded: AsyncEngine) -> None:
    found = await rows(
        seeded,
        "SELECT event_type, source_system, correlation_path, status_path, statuses "
        "FROM config.event_definition",
    )
    assert len(found) == 50
    types = {r[0] for r in found}
    named_by_facts = {e for _, _, expr, _, _ in await _facts(seeded) for e in _event_keys(expr)}
    assert named_by_facts == {
        "salesforce.opportunity.secure_voc",
        "portal.customer.signed_in",
        "customer.first_order_placed",
        "hibcc.hin.issued",
        # the events S01's actions raise, and the facts S01's actions and done condition wait for
        "onboard.records.validated",
        "okta.invitation.sent",
        "onboard.user.created",
        "onboard.account.created",
        "onboard.values.recorded",
        "onboard.identifiers.recorded",
        "onboard.external_ref.added",
        "onboard.workflow.initialised",
        "onboard.workflow.started",
    }
    assert named_by_facts <= types
    assert all(re.fullmatch(r"[a-z0-9_]+(\.[a-z0-9_]+){1,3}", t) for t in types)
    assert all(r[2].startswith("$.") for r in found), "a correlation path is a JSON path"
    for _, _, _, status_path, statuses in found:
        assert (status_path is None) == (statuses is None)


async def test_the_start_event_has_approved_prerequisite_actions_in_order(
    seeded: AsyncEngine,
) -> None:
    found = await rows(
        seeded,
        "SELECT d.event_type, a.position, a.action_type, a.params, a.enabled, a.status, "
        "a.approved_by::text, a.created_by::text FROM config.event_prerequisite_action a "
        "JOIN config.event_definition d ON d.uid = a.event_definition_uid "
        "ORDER BY d.event_type, a.position",
    )
    start = "salesforce.opportunity.secure_voc"
    cc = "command_center"
    expected = [
        (f"{cc}.contact.decided", 1, "record_decision", DECISION_PARAMS),
        (
            f"{cc}.launch.confirmed",
            1,
            "record_decision",
            {"kind": "launch", "outcome": "confirmed"},
        ),
        (
            f"{cc}.onboarding.held",
            1,
            "record_decision",
            {"kind": "case_status", "outcome": "on_hold", "reason_scope": "hold"},
        ),
        (
            f"{cc}.onboarding.resumed",
            1,
            "record_decision",
            {"kind": "case_status", "outcome": "active"},
        ),
        (
            f"{cc}.onboarding.cancelled",
            1,
            "record_decision",
            {"kind": "case_status", "outcome": "cancelled", "reason_scope": "cancel"},
        ),
        ("salesforce.account.unblocked", 1, "record_decision", UNBLOCK_PARAMS),
        ("salesforce.credit.decided", 1, "record_decision", CREDIT_PARAMS),
        (f"{cc}.customer_center.activated", 1, "record_decision", ACTIVATED_PARAMS),
        (f"{cc}.tech_setup.done", 1, "record_decision", {"kind": "tech_setup", "outcome": "done"}),
        (
            f"{cc}.test_order.placed",
            1,
            "record_decision",
            {"kind": "test_order", "outcome": "done"},
        ),
        ("salesforce.pricing.approved", 1, "record_values", PRICING_PARAMS),
        (
            f"{cc}.gpo_enrollment.returned",
            1,
            "record_values",
            {"source": "employee", "fields": ["gpo_status"]},
        ),
        (
            "salesforce.account.number_returned",
            1,
            "record_values",
            {"source": "system", "fields": ["sap_account_number"]},
        ),
        ("hibcc.hin.issued", 1, "record_identifier", HIN_ISSUED_PARAMS),
        ("portal.document.uploaded", 1, "record_document", {"mode": "uploaded"}),
        ("document_ai.document.checked", 1, "record_document", {"mode": "checked"}),
        ("value_sources.value.checked", 1, "record_value_check", {}),
        ("docusign.envelope.completed", 1, "record_document", {"mode": "signed"}),
        (
            "manufacturer.declaration.responded",
            1,
            "record_document",
            {"mode": "received", "document_type": "manufacturer_response"},
        ),
        ("adapters.lookup.responded", 2, "record_identifier", LOOKUP_IDENTIFIER_PARAMS),
        ("adapters.lookup.responded", 1, "record_values", LOOKUP_PARAMS),
        (start, 1, "create_tenant", {}),
        (start, 2, "create_onboarding", {}),
        (start, 3, "record_values", {"source": "sales"}),
        (start, 4, "add_external_ref", {}),
        (start, 5, "create_user", {"is_primary": True}),
        (start, 6, "record_identifier", NPI_PARAMS),
        (start, 7, "create_account", {}),
        ("onboard.setup.restarted", 1, "restart_step", {"step": "S01"}),
    ]
    got = [(r[0], r[1], r[2], parsed(r[3])) for r in found]
    assert sorted(got, key=lambda r: (r[0], r[1])) == sorted(expected, key=lambda r: (r[0], r[1]))
    assert {(r[4], r[5], r[6], r[7]) for r in found} == {
        (True, "approved", DEV_APPROVER, SYSTEM_USER)
    }


async def test_every_configured_prerequisite_action_is_one_the_worker_can_run(
    seeded: AsyncEngine,
) -> None:
    from app.runtime.actions import default_factory

    kinds = {
        r[0] for r in await rows(seeded, "SELECT action_type FROM config.event_prerequisite_action")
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


# ------------------------------------------------------------------ SLA, pins, publishing
async def test_the_sla_clocks_milestones_targets_and_step_marks_exist(seeded: AsyncEngine) -> None:
    clocks = await rows(seeded, "SELECT clock_key FROM config.sla_clock ORDER BY 1")
    assert clocks == [("credit_time",), ("onboarding_time",)]
    targets = await rows(
        seeded,
        "SELECT c.clock_key, t.target_duration::text, t.warn_after::text, t.business_hours, "
        "cal.calendar_key FROM config.sla_target t JOIN config.sla_clock c ON c.uid = t.clock_uid "
        "JOIN config.calendar cal ON cal.uid = t.calendar_uid ORDER BY 1",
    )
    assert targets == [
        ("credit_time", "2 days", "1 day 05:00:00", True, "mckesson_business"),
        ("onboarding_time", "10 days", "8 days", True, "mckesson_business"),
    ]
    marks = await rows(
        seeded,
        "SELECT s.code, ce.fires_when, m.milestone_key, c.clock_key, ce.effect "
        "FROM config.workflow_step_clock_event ce "
        "JOIN config.workflow_step s ON s.uid = ce.workflow_step_uid AND "
        "s.workflow_version_uid = " + PARENT_V + " "
        "JOIN config.sla_milestone m ON m.uid = ce.sla_milestone_uid "
        "JOIN config.sla_clock c ON c.uid = m.clock_uid ORDER BY s.code",
    )
    assert marks == [
        ("S01", "on_done", "onboarding_started", "onboarding_time", "start"),
        ("S10", "on_done", "credit_package_sent", "credit_time", "start"),
        ("S11", "on_done", "credit_decided", "credit_time", "stop"),
        ("S16", "on_done", "account_unlocked", "onboarding_time", "stop"),
    ]


async def test_version_1_pins_every_rule_and_both_targets(seeded: AsyncEngine) -> None:
    pins = await rows(
        seeded,
        "SELECT r.rule_key, rv.version_no, rv.status FROM config.workflow_version_rule p "
        "JOIN config.rule r ON r.uid = p.rule_uid "
        "JOIN config.rule_version rv ON rv.uid = p.rule_version_uid "
        "WHERE p.workflow_version_uid = " + PARENT_V,
    )
    assert {p[0] for p in pins} == RULES
    # the latest approved version: 2 for the stage-catalog rules, 1 for the rest
    assert {(p[0], p[1], p[2]) for p in pins} == {
        (key, 2 if key in STAGE_RULES else 1, "approved") for key in RULES
    }
    targets = await rows(
        seeded,
        "SELECT count(*) FROM config.workflow_version_sla_target "
        "WHERE workflow_version_uid = " + PARENT_V,
    )
    assert targets == [(2,)]


async def test_the_workflow_is_assigned_to_provider_scope_and_approved(
    seeded: AsyncEngine,
) -> None:
    found = await rows(
        seeded,
        "SELECT a.config_scope, a.customer_type_uid IS NULL, a.status, a.approved_by::text, "
        "w.workflow_key FROM config.workflow_for_customer_type a "
        "JOIN config.workflow w ON w.uid = a.workflow_uid WHERE NOT a.for_child",
    )
    assert found == [("provider", True, "approved", DEV_APPROVER, "provider_solutions")]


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


async def test_a_pinned_sla_target_cannot_be_changed(seeded: AsyncEngine) -> None:
    async with seeded.connect() as conn:
        with pytest.raises(DBAPIError, match="pinned"):
            await conn.exec_driver_sql("UPDATE config.sla_target SET warn_after = NULL")
        await conn.rollback()


async def test_publishing_builds_the_snapshot_and_makes_the_version_current(
    seeded: AsyncEngine,
) -> None:
    """Runs publish/090_publish.sql in a transaction that is rolled back, so the draft stays one."""
    publish = (SCRIPTS_DIR / "publish" / "090_publish.sql").read_text(encoding="utf-8")
    async with seeded.connect() as conn:
        trans = await conn.begin()
        try:
            for statement in statements(publish):
                await conn.exec_driver_sql(statement)
            status = (
                await conn.exec_driver_sql(
                    "SELECT status, approved_by::text, published_at IS NOT NULL, "
                    "length(snapshot_sha256), "
                    "snapshot_sha256 = sha256(convert_to(definition_snapshot::text, 'UTF8')) "
                    "FROM config.workflow_version"
                )
            ).all()
            assert [tuple(r) for r in status] == [("published", DEV_APPROVER, True, 32, True)] * 2
            snap = parsed(
                (
                    await conn.exec_driver_sql(
                        "SELECT v.definition_snapshot FROM config.workflow_version v "
                        "JOIN config.workflow w ON w.uid = v.workflow_uid "
                        "WHERE w.workflow_key = 'provider_solutions'"
                    )
                ).scalar_one()
            )
            current = (
                await conn.exec_driver_sql(
                    "SELECT count(*) FROM config.workflow_current_version c "
                    "JOIN config.workflow_version v ON v.uid = c.workflow_version_uid "
                    "WHERE v.status = 'published'"
                )
            ).scalar_one()
            assert current == 2, "both workflows have a current version"
            with pytest.raises(DBAPIError, match="published"):
                async with conn.begin_nested():
                    await conn.exec_driver_sql("UPDATE config.fact_definition SET label = 'x'")
        finally:
            await trans.rollback()
    assert snap["workflow_key"] == "provider_solutions" and snap["version_no"] == 1
    codes = [s["code"] for s in snap["steps"]]
    assert codes[:3] == ["S01", "S21", "S02"], "S21 is shown second"
    assert sorted(codes) == STEP_CODES
    assert len(snap["facts"]) == 96 and len(snap["rule_versions"]) == 34
    assert {t["clock"] for t in snap["sla_targets"]} == {"credit_time", "onboarding_time"}
    s13 = next(s for s in snap["steps"] if s["code"] == "S13")
    assert [d["label"] for d in s13["dependencies"] if d["expiry"]] == [
        "The declaration information is validated"
    ]
    assert len(s13["actions"]) == 5 and s13["change_response"]["freezes_inputs"] is True
    assert snap["parameters"]["reminder_first_gap"] == {"value": "14", "unit": "days"}
    # the invitation flow of S05: a reminder and an expiry are events the step asks for, and tasks
    # that respond to them; no action of the snapshot has a timer of its own
    s05 = next(s for s in snap["steps"] if s["code"] == "S05")
    assert [(a["position"], a["action_type"]) for a in s05["actions"]] == [
        (1, "schedule_event"),
        (2, "create_task"),
        (3, "schedule_event"),
        (4, "create_task"),
    ]
    assert all("timers" not in a for st in snap["steps"] for a in st["actions"])
    assert s05["actions"][0]["params"]["after"] == "48 hours"
    assert s05["actions"][2]["params"]["after"] == "72 hours"
    assert snap["calendars"][0]["calendar"] == "mckesson_business"
    # the snapshot is self-contained: every fact a step names is in it
    fact_keys = {f["fact_key"] for f in snap["facts"]}
    for step in snap["steps"]:
        refs = named(step["done_when"])["facts"]
        for dep in step["dependencies"]:
            refs |= named(dep["condition"])["facts"]
        assert refs <= fact_keys, step["code"]
    after = await rows(
        seeded, "SELECT status, definition_snapshot IS NULL FROM config.workflow_version"
    )
    assert after == [("draft", True)] * 2, "the transaction was rolled back"


# ---------------------------------------------------------------- S21 Contact approval
async def test_contact_approval_is_a_separate_step_shown_second(seeded: AsyncEngine) -> None:
    found = await rows(
        seeded,
        "SELECT s.code, s.step_key, s.scope, s.who, s.done_when, s.position, s.group_label "
        "FROM config.workflow_step s WHERE s.workflow_version_uid = " + PARENT_V + " "
        "ORDER BY s.position",
    )
    assert [r[0] for r in found][:3] == ["S01", "S21", "S02"], "second, after S01"
    code, key, scope, who, done, position, group = found[1]
    assert (code, key, scope, list(who), position, group) == (
        "S21",
        "contact_approval",
        "onboarding",
        ["sales_ops"],
        2,
        "Start and intake",
    )
    assert parsed(done) == {"all": [{"fact": "contact_approved"}, {"fact": "invitation_sent"}]}, (
        "approved AND invited"
    )


async def test_contact_approval_starts_on_the_recorded_contact_and_creates_a_sales_ops_task(
    seeded: AsyncEngine,
) -> None:
    deps = [d for d in await _dependencies(seeded) if d[0] == "S21"]
    assert deps == [
        ("S21", "The primary contact is recorded", {"fact": "primary_contact_email_known"}, True)
    ]
    action = await rows(
        seeded,
        "SELECT a.fires_when, a.action_type, q.queue_key FROM config.workflow_step_action a "
        "JOIN config.workflow_step s ON s.uid = a.workflow_step_uid AND "
        "s.workflow_version_uid = " + PARENT_V + " "
        "JOIN config.queue q ON q.uid = a.queue_uid WHERE s.code = 'S21'",
    )
    assert [tuple(a) for a in action] == [("on_start", "create_task", "sales_ops")]


async def test_the_invitation_waits_for_the_contact_to_be_approved(seeded: AsyncEngine) -> None:
    deps = {
        label: (cond, material)
        for c, label, cond, material in await _dependencies(seeded)
        if c == "S05"
    }
    assert deps["The primary contact is approved"] == ({"fact": "contact_approved"}, False)
    assert "Primary contact email known" in deps and len(deps) == 3, "launch, email, approval"


async def test_the_approval_is_a_decision_of_a_person_recorded_from_an_event(
    seeded: AsyncEngine,
) -> None:
    fact = next(f for f in await _facts(seeded) if f[0] == "contact_approved")
    assert fact[1] == "onboarding" and fact[2] == {
        "decision_is": {"kind": "contact_approval", "outcomes": ["approved"]}
    }
    event = await rows(
        seeded,
        "SELECT source_system, statuses FROM config.event_definition "
        "WHERE event_type = 'command_center.contact.decided'",
    )
    assert [(e[0], list(e[1])) for e in event] == [("command_center", ["approved", "rejected"])]


# ------------------------------------------------------------ the child workflow (provider_site)
async def test_the_child_workflow_is_child_only_and_has_every_step_of_the_parent(
    seeded: AsyncEngine,
) -> None:
    flag = await rows(
        seeded,
        "SELECT workflow_key, child_only FROM config.workflow ORDER BY workflow_key",
    )
    assert flag == [("provider_site", True), ("provider_solutions", False)]
    steps = await rows(
        seeded,
        "SELECT w.workflow_key, s.code, s.step_key, s.scope, s.done_when, s.when_satisfied "
        "FROM config.workflow_step s "
        "JOIN config.workflow_version v ON v.uid = s.workflow_version_uid "
        "JOIN config.workflow w ON w.uid = v.workflow_uid ORDER BY w.workflow_key, s.code",
    )
    parent = [r for r in steps if r[0] == "provider_solutions"]
    child = [r for r in steps if r[0] == "provider_site"]
    assert len(parent) == 21
    assert [(r[1], r[2], r[3]) for r in child] == [(r[1], r[2], r[3]) for r in parent]
    assert [(r[1], parsed(r[4])) for r in child if r[1] != "S01"] == [
        (r[1], parsed(r[4])) for r in parent if r[1] != "S01"
    ], "the child is a copy: the configurator changes it from there (S01 is its own)"


async def test_the_child_skips_a_satisfied_step_except_s15_and_the_parent_always_runs(
    seeded: AsyncEngine,
) -> None:
    found = await rows(
        seeded,
        "SELECT w.workflow_key, s.code, s.when_satisfied FROM config.workflow_step s "
        "JOIN config.workflow_version v ON v.uid = s.workflow_version_uid "
        "JOIN config.workflow w ON w.uid = v.workflow_uid",
    )
    assert {
        code for key, code, mode in found if key == "provider_solutions" and mode != "run"
    } == set()
    child = {code: mode for key, code, mode in found if key == "provider_site"}
    assert child["S15"] == "run", "S15 queues the site's own master data task"
    assert child["S10"] == "skip", "the parent did the customer's credit work"
    assert {mode for code, mode in child.items() if code != "S15"} == {"skip"}


async def test_the_child_workflow_is_assigned_for_children_to_the_default_and_every_archetype(
    seeded: AsyncEngine,
) -> None:
    found = await rows(
        seeded,
        "SELECT ct.customer_type_key, a.status FROM config.workflow_for_customer_type a "
        "JOIN config.workflow w ON w.uid = a.workflow_uid "
        "LEFT JOIN config.customer_type ct ON ct.uid = a.customer_type_uid "
        "WHERE a.for_child AND w.workflow_key = 'provider_site' "
        "ORDER BY ct.customer_type_key NULLS FIRST",
    )
    assert found == [
        (None, "approved"),
        ("gpo", "approved"),
        ("healthcare_network", "approved"),
        ("independent_pharmacy", "approved"),
        ("ltc_facility", "approved"),
        ("other", "approved"),
    ]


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


async def test_the_published_snapshots_carry_when_satisfied_and_inherit(
    seeded: AsyncEngine,
) -> None:
    publish = (SCRIPTS_DIR / "publish" / "090_publish.sql").read_text(encoding="utf-8")
    async with seeded.connect() as conn:
        trans = await conn.begin()
        try:
            for statement in statements(publish):
                await conn.exec_driver_sql(statement)
            found = (
                await conn.exec_driver_sql(
                    "SELECT w.workflow_key, v.definition_snapshot FROM config.workflow_version v "
                    "JOIN config.workflow w ON w.uid = v.workflow_uid ORDER BY w.workflow_key"
                )
            ).all()
        finally:
            await trans.rollback()
    snaps = {key: parsed(snap) for key, snap in found}
    for key, snap in snaps.items():  # the engine's strict parser accepts both
        read = parse_snapshot(snap)
        assert read.workflow_key == key and len(read.steps) == 21
    assert snaps["provider_site"]["workflow_key"] == "provider_site"
    child_steps = {s["code"]: s["when_satisfied"] for s in snaps["provider_site"]["steps"]}
    assert child_steps["S15"] == "run" and child_steps["S10"] == "skip"
    assert {s["when_satisfied"] for s in snaps["provider_solutions"]["steps"]} == {"run"}
    fields = {f["field_key"]: f["inherit"] for f in snaps["provider_site"]["data_fields"]}
    assert fields["dea_number"] is False and fields["npi_result"] is True


async def test_the_shell_account_process_has_a_request_and_a_finished_request_for_each_site(
    seeded: AsyncEngine,
) -> None:
    """S04 asks MDM for a shell account, S15 sends the finished request; the child copies both."""
    found = await rows(
        seeded,
        "SELECT w.workflow_key, s.code, a.position, a.action_type, a.params->>'title', "
        "ad.adapter_key || '.' || o.operation_key "
        "FROM config.workflow_step_action a "
        "JOIN config.workflow_step s ON s.uid = a.workflow_step_uid "
        "JOIN config.workflow_version v ON v.uid = s.workflow_version_uid "
        "JOIN config.workflow w ON w.uid = v.workflow_uid "
        "LEFT JOIN config.adapter_operation o ON o.uid = a.adapter_operation_uid "
        "LEFT JOIN config.adapter ad ON ad.uid = o.adapter_uid "
        "WHERE s.code IN ('S04', 'S15') AND a.fires_when = 'on_start' ORDER BY 1, 2, 3",
    )
    for workflow in ("provider_site", "provider_solutions"):
        mine = [tuple(r[1:]) for r in found if r[0] == workflow]
        assert mine == [
            ("S04", 1, "call_adapter", None, "salesforce.request_account_number"),
            (
                "S04",
                2,
                "create_task",
                "Create the shell account and record the SAP account number",
                None,
            ),
            ("S15", 1, "create_task", "Complete the account setup (finished request)", None),
            ("S15", 3, "call_adapter", None, "salesforce.complete_account"),
        ], workflow
