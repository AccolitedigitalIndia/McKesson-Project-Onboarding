"""MPL-351 acceptance criteria -> the real tests that prove them (customer BFF).

Each entry names a test file (from the repository root) and a test function in it. The test fails
if a named test no longer exists, so deleting or renaming one breaks this gate instead of silently
weakening a criterion. The files are parsed, never imported or run: no database is needed here.
"""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]

ACCEPTANCE: dict[str, list[tuple[str, str]]] = {
    "AC1 deny by default": [
        (
            "apps/mckesson-onboard-bff-customer/tests/test_authz.py",
            "test_every_route_in_the_app_has_a_declaration",
        ),
        (
            "apps/mckesson-onboard-bff-customer/tests/test_authz.py",
            "test_an_undeclared_route_stops_the_start",
        ),
        (
            "apps/mckesson-onboard-bff-customer/tests/test_authz.py",
            "test_a_forgotten_decorator_is_a_403_with_one_route_undeclared_line",
        ),
    ],
    "AC2 roles match the matrix": [
        (
            "apps/mckesson-onboard-bff-customer/itests/test_role_matrix_routes.py",
            "test_role_matrix_every_role_every_route",
        ),
        (
            "apps/mckesson-onboard-bff-customer/itests/test_role_matrix_routes.py",
            "test_role_matrix_every_permission_code_every_route",
        ),
        (
            "apps/mckesson-onboard-bff-customer/tests/test_authz.py",
            "test_every_declared_data_route_is_in_the_matrix_table",
        ),
        (
            "apps/mckesson-onboard-bff-customer/itests/test_internal_action_permissions.py",
            "test_each_action_needs_its_own_permission",
        ),
    ],
    "AC3 access denied shown": [
        (
            "apps/mckesson-onboard-bff-customer/tests/logging_adr0005/test_access_denied.py",
            "test_a_denial_has_the_envelope_and_the_reference_matches_the_response_header",
        ),
        (
            "apps/mckesson-onboard-bff-customer/tests/logging_adr0005/test_access_denied.py",
            "test_a_denial_is_logged_once_with_a_reason_and_the_route",
        ),
        (
            "apps/mckesson-onboard-bff-customer/tests/test_customer_isolation.py",
            "test_a_refused_customer_gets_the_envelope_and_the_denial_is_logged",
        ),
    ],
    "AC4 customer isolation": [
        (
            "apps/mckesson-onboard-bff-customer/tests/test_customer_isolation.py",
            "test_an_upload_for_another_customer_is_refused",
        ),
        (
            "apps/mckesson-onboard-bff-customer/tests/test_customer_isolation.py",
            "test_an_upload_does_not_reveal_whether_a_customer_exists",
        ),
        (
            "apps/mckesson-onboard-bff-customer/tests/test_customer_isolation.py",
            "test_another_customers_id_is_refused_and_looks_like_an_id_nobody_holds",
        ),
        (
            "apps/mckesson-onboard-bff-customer/tests/test_isolation_boot_check.py",
            "test_app_refuses_to_start_in_production_without_database",
        ),
    ],
    "AC5 direct API calls meet the same checks": [
        (
            "apps/mckesson-onboard-bff-customer/tests/test_direct_api_calls.py",
            "test_no_credentials_is_401",
        ),
        (
            "apps/mckesson-onboard-bff-customer/tests/test_direct_api_calls.py",
            "test_a_garbage_token_is_401",
        ),
        (
            "apps/mckesson-onboard-bff-customer/tests/test_direct_api_calls.py",
            "test_an_unknown_session_cookie_is_401",
        ),
        (
            "apps/mckesson-onboard-bff-customer/tests/test_direct_api_calls.py",
            "test_the_public_routes_are_exactly_the_expected_ones",
        ),
        (
            "apps/mckesson-onboard-bff-customer/tests/test_isolation_boot_check.py",
            "test_app_refuses_to_start_in_production_without_database",
        ),
    ],
    "AC6 suggestions and lookups scoped": [
        (
            "apps/mckesson-onboard-bff-customer/tests/test_customer_isolation.py",
            "test_a_dea_lookup_does_not_reveal_another_customers_name",
        ),
        (
            "apps/mckesson-onboard-bff-customer/tests/test_customer_isolation.py",
            "test_an_accreditation_lookup_looks_the_same_for_another_customers_npi",
        ),
        (
            "apps/mckesson-onboard-bff-customer/tests/test_customer_isolation.py",
            "test_staff_see_every_customers_lookup",
        ),
        (
            "apps/mckesson-onboard-bff-customer/tests/logging_adr0005/test_masking.py",
            "test_tax_id_and_ein_are_redacted_in_logs",
        ),
        (
            "apps/mckesson-onboard-bff-customer/tests/test_routes_brokers.py",
            "test_broker_credit_lookup_logs_no_tax_id",
        ),
    ],
}

# The criteria that do not apply here, kept as explicit entries (never silently missing).
NOT_APPLICABLE: dict[str, str] = {}

PAIRS = [(ac, path, name) for ac, tests in ACCEPTANCE.items() for path, name in tests]


def _tests(path: str) -> dict[str, ast.FunctionDef | ast.AsyncFunctionDef]:
    tree = ast.parse((ROOT / path).read_text(encoding="utf-8"))
    return {
        node.name: node
        for node in ast.walk(tree)
        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef)
        and node.name.startswith("test_")
    }


def _test_names(path: str) -> set[str]:
    return set(_tests(path))


def _dotted(node: ast.AST) -> str:
    """``pytest.mark.skip`` for the node of that expression (a call's callee, a decorator)."""
    if isinstance(node, ast.Call):
        node = node.func
    parts: list[str] = []
    while isinstance(node, ast.Attribute):
        parts.append(node.attr)
        node = node.value
    if isinstance(node, ast.Name):
        parts.append(node.id)
    return ".".join(reversed(parts))


def _is_hollow(test: ast.FunctionDef | ast.AsyncFunctionDef) -> str | None:
    """Why a test proves nothing, from its source alone (it is never run here): it is switched
    off for good, or it checks nothing (no ``assert``, no ``pytest.raises`` / ``pytest.fail``)."""
    for decorator in test.decorator_list:
        if _dotted(decorator) in {"pytest.mark.skip", "pytest.mark.xfail"}:
            return "is skipped or expected to fail"
    checks = False
    for node in ast.walk(test):
        if isinstance(node, ast.Call) and _dotted(node) in {"pytest.skip", "pytest.xfail"}:
            return "skips itself"
        if isinstance(node, ast.Assert) or (
            isinstance(node, ast.Call) and _dotted(node) in {"pytest.raises", "pytest.fail"}
        ):
            checks = True
    return None if checks else "has no assert (and no pytest.raises)"


def _problem(path: str, name: str) -> str | None:
    """Why a named test does not count, or None when it exists (a ``test_`` function there) and
    can fail: not skipped for good, and checking something. That is still a reading of the source,
    not a run: the suites themselves are what run the tests."""
    if not (ROOT / path).is_file():
        return f"{path} is gone"
    tests = _tests(path)
    if name not in tests:
        return f"{name} is not a test in {path}"
    hollow = _is_hollow(tests[name])
    return f"{name} in {path} {hollow}" if hollow else None


@pytest.mark.parametrize(("ac", "path", "name"), PAIRS)
def test_the_named_test_exists(ac: str, path: str, name: str) -> None:
    assert _problem(path, name) is None, f"{ac}: {_problem(path, name)}"


def test_every_acceptance_criterion_names_at_least_one_test() -> None:
    assert all(ACCEPTANCE.values())


def test_all_six_acceptance_criteria_are_named() -> None:
    """Deleting a whole criterion must fail: the six keys AC1..AC6 are always there, either with
    tests or as an explicit not-applicable entry."""
    keys = [*ACCEPTANCE, *NOT_APPLICABLE]
    assert sorted(key.split()[0] for key in keys) == [f"AC{n}" for n in range(1, 7)]
    assert all(reason.startswith("N/A: ") for reason in NOT_APPLICABLE.values())


def test_the_checker_fails_for_a_name_that_does_not_exist() -> None:
    """The gate cannot pass vacuously: a missing test, a missing file and a helper that is not a
    ``test_`` function are all reported."""
    this_file = Path(__file__).resolve().relative_to(ROOT).as_posix()
    assert _problem(this_file, "test_no_such_test_was_ever_written") is not None
    assert _problem("no/such/file.py", "test_anything") is not None
    assert _problem(this_file, "_problem") is not None  # defined here, but not a test_ function
    assert _problem(this_file, "test_the_checker_fails_for_a_name_that_does_not_exist") is None
