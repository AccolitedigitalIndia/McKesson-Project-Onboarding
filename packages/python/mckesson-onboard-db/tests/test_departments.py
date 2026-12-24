"""The department definitions the task model reads, and the frozen copy in migration TASK_0001."""

from __future__ import annotations

import importlib.util
import pathlib

from mckesson_db import departments as d

VERSIONS = pathlib.Path(__file__).resolve().parents[1] / "migrations" / "versions"


def test_a_role_key_belongs_to_a_department_or_to_none() -> None:
    assert d.department_of("credit.specialist") == "credit"
    assert d.department_of("customer_success.team_lead") == "customer_success"
    for other in ("bd.sales_ae", "onboarding.team_lead", "primary", "credit", "credit.admin", None):
        assert d.department_of(other) is None


def test_every_department_has_a_team_lead_and_a_specialist_role() -> None:
    for department in d.DEPARTMENTS:
        assert d.department_of(d.team_lead_role(department)) == department
        assert d.is_team_lead(d.team_lead_role(department))
        assert not d.is_team_lead(d.specialist_role(department))


def test_the_migration_keeps_the_same_departments_and_permissions() -> None:
    spec = importlib.util.spec_from_file_location(
        "task_0001", VERSIONS.parent / "archive" / "TASK_0001_task_assignment.py"
    )
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    assert tuple(module._DEPARTMENTS) == d.DEPARTMENTS
    assert module._ROLES == [d.team_lead_role(x) for x in d.DEPARTMENTS]
    assert frozenset(module._CODES) == d.TEAM_LEAD_PERMISSIONS
