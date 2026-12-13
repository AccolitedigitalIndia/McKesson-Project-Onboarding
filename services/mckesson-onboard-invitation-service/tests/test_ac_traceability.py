"""MPL-351 acceptance criteria -> the real tests that prove them (invitation service).

Each entry names a test file (from the repository root) and a test function in it. The test fails
if a named test no longer exists, so deleting or renaming one breaks this gate instead of silently
weakening a criterion. The files are parsed, never imported or run: no database is needed here.
AC4 and AC6 (customer isolation, customer lookups) do not apply here: the service only answers
the trusted caller that holds the API key. AC2 is the trusted-service rule.
"""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]

ACCEPTANCE: dict[str, list[tuple[str, str]]] = {
    "AC1 deny by default": [
        (
            "services/mckesson-onboard-invitation-service/tests/test_authz.py",
            "test_every_route_is_declared",
        ),
        (
            "services/mckesson-onboard-invitation-service/tests/test_authz.py",
            "test_a_route_added_without_a_declaration_is_refused",
        ),
    ],
    "AC2 roles match the matrix": [
        (
            "services/mckesson-onboard-invitation-service/tests/test_authz.py",
            "test_a_trusted_route_needs_no_user",
        ),
        (
            "services/mckesson-onboard-invitation-service/tests/test_authz.py",
            "test_right_key_200",
        ),
    ],
    "AC3 access denied shown": [
        (
            "services/mckesson-onboard-invitation-service/tests/test_authz.py",
            "test_each_refusal_logs_one_access_denied_with_its_reason_and_never_the_key",
        ),
    ],
    "AC5 direct API calls meet the same checks": [
        (
            "services/mckesson-onboard-invitation-service/tests/test_authz.py",
            "test_wrong_key_401",
        ),
        (
            "services/mckesson-onboard-invitation-service/tests/test_authz.py",
            "test_every_wrong_form_of_the_key_is_401",
        ),
        (
            "services/mckesson-onboard-invitation-service/tests/test_authz.py",
            "test_no_key_configured_refuses_in_production",
        ),
        (
            "services/mckesson-onboard-invitation-service/tests/test_authz.py",
            "test_start_up_refuses_outside_local_without_a_key",
        ),
    ],
}

# The criteria that do not apply here, kept as explicit entries (never silently missing).
_WHY = "N/A: The service only answers the trusted caller that holds the API key."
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
