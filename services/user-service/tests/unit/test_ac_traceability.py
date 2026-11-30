"""MPL-351 acceptance criteria -> the real tests that prove them (user service).

Each entry names a test file (from the repository root) and a test function in it. The test fails
if a named test no longer exists, so deleting or renaming one breaks this gate instead of silently
weakening a criterion. The files are parsed, never imported or run: no database is needed here.
AC4 and AC6 (customer isolation, customer lookups) do not apply here: the service only answers
trusted callers (the BFFs), which scope the data. AC2 is the trusted-service rule: a user caller is
refused on a service route and a service caller on a user route.
"""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[4]

ACCEPTANCE: dict[str, list[tuple[str, str]]] = {
    "AC1 deny by default": [
        (
            "services/user-service/tests/unit/test_route_guard.py",
            "test_every_route_declares_who_may_call_it",
        ),
        (
            "services/user-service/tests/unit/test_route_guard.py",
            "test_a_route_added_without_a_declaration_is_refused_at_startup",
        ),
        (
            "services/user-service/tests/unit/test_route_guard.py",
            "test_a_route_added_without_a_declaration_is_403_even_with_the_service_secret",
        ),
    ],
    "AC2 roles match the matrix": [
        (
            "services/user-service/tests/unit/test_route_guard.py",
            "test_a_trusted_service_route_refuses_a_user_caller",
        ),
        (
            "services/user-service/tests/unit/test_route_guard.py",
            "test_a_user_route_refuses_a_trusted_service_caller",
        ),
        (
            "services/user-service/tests/unit/test_route_guard.py",
            "test_a_users_bearer_token_does_not_open_a_trusted_service_route",
        ),
    ],
    "AC3 access denied shown": [
        (
            "services/user-service/tests/unit/test_route_guard.py",
            "test_a_refused_service_call_is_logged_once_without_the_credential",
        ),
    ],
    "AC5 direct API calls meet the same checks": [
        (
            "services/user-service/tests/unit/test_direct_calls.py",
            "test_a_call_without_the_service_credential_is_401",
        ),
        (
            "services/user-service/tests/unit/test_direct_calls.py",
            "test_the_credential_in_the_query_string_does_not_count",
        ),
        (
            "services/user-service/tests/unit/test_direct_calls.py",
            "test_only_health_and_ready_answer_without_a_credential",
        ),
        (
            "services/user-service/tests/unit/test_route_guard.py",
            "test_trusted_route_with_no_service_token_configured_is_refused",
        ),
    ],
}

# The criteria that do not apply here, kept as explicit entries (never silently missing).
_WHY = "N/A: The service only answers trusted callers (the BFFs), which scope the data."
NOT_APPLICABLE: dict[str, str] = {
    "AC4 customer isolation": _WHY,
    "AC6 suggestions and lookups scoped": _WHY,
}

PAIRS = [(ac, path, name) for ac, tests in ACCEPTANCE.items() for path, name in tests]


def _test_names(path: str) -> set[str]:
    tree = ast.parse((ROOT / path).read_text(encoding="utf-8"))
    return {
        node.name
        for node in ast.walk(tree)
        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef)
        and node.name.startswith("test_")
    }


def _problem(path: str, name: str) -> str | None:
    """Why a named test does not count, or None when it exists (a ``test_`` function there)."""
    if not (ROOT / path).is_file():
        return f"{path} is gone"
    if name not in _test_names(path):
        return f"{name} is not a test in {path}"
    return None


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
