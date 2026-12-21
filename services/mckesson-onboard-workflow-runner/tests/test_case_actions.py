"""The status rules of the case action door, without a database (the route: itests)."""

from __future__ import annotations

import pytest
from authz_core import declaration_of

from app.routes.case_actions import _status_refusal, case_action, effective_status


@pytest.mark.parametrize(
    ("status", "wanted", "effective"),
    [
        ("active", None, "active"),
        ("active", "on_hold", "on_hold"),  # a hold accepted, not applied yet
        ("on_hold", "active", "active"),  # a resume accepted, not applied yet
        ("active", "cancelled", "cancelled"),
        ("on_hold", "cancelled", "cancelled"),
        ("cancelled", "active", "cancelled"),  # a late resume is ignored by the controller
        ("complete", "cancelled", "complete"),
        ("postponed", "on_hold", "postponed"),
    ],
)
def test_the_status_counted_is_the_one_the_controller_will_apply(
    status: str, wanted: str | None, effective: str
) -> None:
    assert effective_status(status, wanted) == effective


@pytest.mark.parametrize(
    ("action", "status", "refused"),
    [
        ("hold", "active", None),
        ("hold", "on_hold", "case_not_active"),
        ("hold", "cancelled", "case_not_active"),
        ("resume", "on_hold", None),
        ("resume", "active", "case_not_on_hold"),
        ("cancel", "active", None),
        ("cancel", "on_hold", None),
        ("cancel", "cancelled", "case_closed"),
        ("cancel", "complete", "case_closed"),
    ],
)
def test_an_action_applies_only_to_its_statuses(
    action: str, status: str, refused: str | None
) -> None:
    found = _status_refusal(action, status)
    assert (found[0] if found else None) == refused


def test_the_route_admits_only_the_staff_bff() -> None:
    declaration = declaration_of(case_action)
    assert declaration is not None and declaration.callers == ("bff-internal",)
