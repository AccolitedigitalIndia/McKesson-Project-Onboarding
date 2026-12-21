"""Case Details "Review & release": what Sales reviews before releasing a case.

Author: Mehzabeen Malik
"""

from __future__ import annotations

import asyncio

import pytest
from app.cases import get_case_source
from shared_api import CaseStatus, StaffRole
from testing.scope import EVERYTHING
from testing.staff_client import (
    LEAD,
    SALES,
    SES,
    client_for,
)

pytestmark = pytest.mark.usefixtures("fresh_cases")

SALES_ROLE, L = StaffRole.bd_sales_ae, StaffRole.onboarding_team_lead


def _detail(email: str, role: StaffRole, case_id: str, **kwargs: object) -> dict:
    res = client_for(email, role, **kwargs).get(
        f"/api/cases/{case_id}", params={"role": role.value}
    )
    assert res.status_code == 200, res.text
    return res.json()


def _review(case_id: str = "c12") -> dict:
    return _detail(SALES, SALES_ROLE, case_id)["releaseReview"]


def _settle(issue_id: str, body: dict, case_id: str = "c12", **kwargs: object):
    return client_for(SALES, SALES_ROLE, **kwargs).post(
        f"/api/cases/{case_id}/release-review/issues/{issue_id}", json=body
    )


def _config(key: str, body: dict, case_id: str = "c12", **kwargs: object):
    return client_for(SALES, SALES_ROLE, **kwargs).post(
        f"/api/cases/{case_id}/release-review/config/{key}", json=body
    )


def _case(case_id: str):
    return next(c for c in asyncio.run(get_case_source().cases(EVERYTHING)) if c.id == case_id)


def test_sales_sees_the_opportunity_beside_the_lookups() -> None:
    review = _review()
    checks = {f["label"]: f["check"] for f in review["fields"]}
    assert checks["NPI"] == "match"
    assert checks["Number of locations"] == "differs" and checks["Legal name"] == "differs"
    assert [i["id"] for i in review["issues"]] == ["r1", "r2"]
    assert review["openIssues"] == 2 and review["canEdit"] is True
    assert review["contact"] == "Dr. Mei Chen"
    assert [k["key"] for k in review["config"]] == ["segment", "documents", "regulatory", "gpo"]
    assert review["config"][0]["value"] == "Dermatology · single site"


def test_a_case_with_nothing_that_differs_has_no_issues() -> None:
    review = _review("c14")
    assert review["issues"] == [] and review["openIssues"] == 0
    assert {f["check"] for f in review["fields"]} == {"match"}


def test_only_sales_gets_the_review_and_only_before_the_release() -> None:
    # A released case, and a role that is not Sales.
    assert _detail(SALES, SALES_ROLE, "c04")["releaseReview"] is None
    assert _detail(LEAD, L, "c04")["releaseReview"] is None
    # The differences do not stop a release (WF v2.1): Sales decides.
    res = client_for(SALES, SALES_ROLE).post("/api/cases/c12/release")
    assert res.status_code == 200, res.text
    assert _detail(SALES, SALES_ROLE, "c12")["releaseReview"] is None
    assert _case("c12").status is CaseStatus.in_progress and _case("c12").release_issues == 0


def test_resolving_takes_one_value_for_both() -> None:
    res = _settle("r1", {"action": "resolve"})
    assert res.status_code == 422 and res.json()["detail"] == "value_required"
    res = _settle("r1", {"action": "resolve", "use": "external", "note": "Second site opened."})
    assert res.status_code == 200, res.text
    review = res.json()
    row = next(f for f in review["fields"] if f["label"] == "Number of locations")
    assert row["opportunity"] == row["external"] == "2" and row["check"] == "resolved"
    issue = review["issues"][0]
    assert issue["settled"] == "resolved" and issue["note"] == "Using 2. Second site opened."
    assert review["openIssues"] == 1
    # The dashboard counts what is left.
    assert _case("c12").release_issues == 1
    again = _settle("r1", {"action": "resolve", "use": "opportunity"})
    assert again.status_code == 409 and again.json()["detail"] == "already_settled"


def test_overriding_keeps_the_opportunity_value_and_needs_a_reason() -> None:
    res = _settle("r2", {"action": "override", "note": "  "})
    assert res.status_code == 422 and res.json()["detail"] == "reason_required"
    res = _settle("r2", {"action": "override", "note": "Suffix is on the W-9."})
    assert res.status_code == 200, res.text
    review = res.json()
    row = next(f for f in review["fields"] if f["label"] == "Legal name")
    assert row["opportunity"] == "Chen Dermatology Group" and row["check"] == "overridden"
    assert review["issues"][1]["note"] == "Suffix is on the W-9."
    # Logged to the case, without the reason.
    activity = _detail(SALES, SALES_ROLE, "c12")["recentActivity"]
    assert activity[0]["text"] == "Overrode review issue: Legal name"


def test_changing_a_setting_needs_one_of_its_options_and_a_reason() -> None:
    res = _config("gpo", {"value": "Maybe", "reason": "x"})
    assert res.status_code == 422 and res.json()["detail"] == "unknown_value"
    assert _config("gpo", {"value": "Not required"}).status_code == 422
    assert _config("nope", {"value": "Required", "reason": "x"}).status_code == 404
    res = _config("gpo", {"value": "Not required", "reason": "Not a GPO member."})
    assert res.status_code == 200, res.text
    assert {k["key"]: k["value"] for k in res.json()["config"]}["gpo"] == "Not required"


def test_an_unknown_difference_is_not_found() -> None:
    assert _settle("zzz", {"action": "override", "note": "x"}).status_code == 404


def test_only_the_cases_own_rep_with_the_release_permission_may_change_the_review() -> None:
    body = {"action": "override", "note": "x"}
    # Another tenant: the case does not exist for them.
    assert _settle("r1", body, tenants=(SES,)).status_code == 404
    # Without `case.release` the interceptor refuses.
    assert _settle("r1", body, permissions=frozenset({"queue.view_own"})).status_code == 403
    # Another role holding the code still cannot: the review is Sales'.
    codes = frozenset({"queue.view_own", "queue.view_team", "case.release"})
    res = client_for(LEAD, L, permissions=codes).post(
        "/api/cases/c12/release-review/issues/r1", json=body
    )
    assert res.status_code in (403, 404)
    assert _review()["openIssues"] == 2


def test_a_released_case_has_no_review_to_change() -> None:
    assert client_for(SALES, SALES_ROLE).post("/api/cases/c12/release").status_code == 200
    res = _settle("r1", {"action": "override", "note": "x"})
    assert res.status_code == 409 and res.json()["detail"] == "not_ready_for_review"
