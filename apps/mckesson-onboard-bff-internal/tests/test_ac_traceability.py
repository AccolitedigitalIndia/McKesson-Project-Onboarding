"""MPL-351 acceptance criteria -> the real tests that prove them (staff BFF).

Each entry names a test file (from the repository root) and a test function in it. The test fails
if a named test no longer exists, so deleting or renaming one breaks this gate instead of silently
weakening a criterion. The files are parsed, never imported or run: no database is needed here.
AC4 and AC6 (customer isolation, customer lookups) do not apply: this BFF serves staff only.
"""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]

ACCEPTANCE: dict[str, list[tuple[str, str]]] = {
    "AC1 deny by default": [
        (
            "apps/mckesson-onboard-bff-internal/tests/test_route_declarations.py",
            "test_every_route_of_the_real_app_declares_something",
        ),
        (
            "apps/mckesson-onboard-bff-internal/tests/test_route_declarations.py",
            "test_a_route_with_no_declaration_stops_the_start",
        ),
        (
            "apps/mckesson-onboard-bff-internal/itests/test_authz_matrix.py",
            "test_every_staff_route_is_declared",
        ),
    ],
    "AC2 roles match the matrix": [
        (
            "apps/mckesson-onboard-bff-internal/itests/test_authz_matrix.py",
            "test_role_matrix_every_role_every_staff_route",
        ),
    ],
    "AC3 access denied shown": [
        (
            "apps/mckesson-onboard-bff-internal/itests/test_authz_matrix.py",
            "test_access_denied_envelope_and_single_log_line",
        ),
        (
            "apps/mckesson-onboard-bff-internal/itests/test_direct_api_calls_db.py",
            "test_a_refusal_carries_the_envelope_a_script_can_quote",
        ),
    ],
    "AC5 direct API calls meet the same checks": [
        (
            "apps/mckesson-onboard-bff-internal/tests/test_direct_api_calls.py",
            "test_no_session_is_401",
        ),
        (
            "apps/mckesson-onboard-bff-internal/itests/test_direct_api_calls_db.py",
            "test_direct_calls_bad_credentials_all_401",
        ),
        (
            "apps/mckesson-onboard-bff-internal/itests/test_direct_api_calls_db.py",
            "test_the_permission_routes_refuse_the_wrong_staff_member",
        ),
        (
            "apps/mckesson-onboard-bff-internal/tests/test_direct_api_calls.py",
            "test_the_only_routes_that_need_no_permission_are_the_listed_ones",
        ),
    ],
}

# The criteria that do not apply here, kept as explicit entries (never silently missing).
_WHY = "N/A: This BFF serves staff only: customer isolation and customer lookups do not apply."
NOT_APPLICABLE: dict[str, str] = {
    "AC4 customer isolation": _WHY,
    "AC6 suggestions and lookups scoped": _WHY,
}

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
