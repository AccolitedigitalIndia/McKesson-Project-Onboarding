"""A reader of a caller's data has to be GIVEN the caller's scope (ADR-0008).

A ``scope=None`` default meant "no filter": a new caller that forgot the argument would have read
every tenant's cases. The scope is now a required argument everywhere data is read for a request,
and the one reader that needs every case (the evaluator) has its own name, ``workflow_unscoped``.
"""

from __future__ import annotations

import inspect
from collections.abc import Callable
from typing import Any

import pytest

from app.console import service
from app.repository.staff import StaffRepository
from app.repository.view import ViewRepository, _only

USER_FACING: list[tuple[str, Callable[..., Any]]] = [
    ("ViewRepository.active_workflows", ViewRepository.active_workflows),
    ("ViewRepository.visible", ViewRepository.visible),
    ("ViewRepository.workflow", ViewRepository.workflow),
    ("ViewRepository.outbox_list", ViewRepository.outbox_list),
    ("ViewRepository.inbox", ViewRepository.inbox),
    ("StaffRepository.with_role", StaffRepository.with_role),
    ("StaffRepository.holds", StaffRepository.holds),
    ("service.list_workflows", service.list_workflows),
    ("service.workflow_detail", service.workflow_detail),
    ("service.list_outbox", service.list_outbox),
    ("service.list_inbox", service.list_inbox),
    ("service.salesforce_id_check", service.salesforce_id_check),
    ("_only", _only),
]


@pytest.mark.parametrize(("name", "function"), USER_FACING, ids=[n for n, _ in USER_FACING])
def test_the_scope_is_required_and_cannot_be_none(name: str, function: Callable[..., Any]) -> None:
    parameter = inspect.signature(function).parameters["scope"]
    assert parameter.default is inspect.Parameter.empty, f"{name}: scope must have no default"
    assert "None" not in str(parameter.annotation), f"{name}: scope must not accept None"


def test_the_reader_that_needs_every_case_has_its_own_name_and_no_scope() -> None:
    assert "scope" not in inspect.signature(ViewRepository.workflow_unscoped).parameters
