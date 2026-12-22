"""Case Details: the guards every route shares (tenant, the view permission, what is logged).

Author: Mehzabeen Malik
"""

from __future__ import annotations

import asyncio

import pytest
from app.routes import cases as case_routes
from fastapi.routing import APIRoute
from mckesson_db.access import TenantInfo
from shared_api import StaffRole
from structlog.testing import capture_logs
from testing.scope import EVERYTHING
from testing.staff_client import LEAD, MCKESSON, SALES, SES, client_for

pytestmark = pytest.mark.usefixtures("fresh_cases")

S, L = StaffRole.onboarding_specialist, StaffRole.onboarding_team_lead
SALES_ROLE = StaffRole.bd_sales_ae
EVERY_ROLE = tuple(StaffRole)
# Every code a case route declares, so only the tenant stands between the caller and the case.
EVERY_CODE = frozenset(
    {
        "queue.view_own",
        "queue.view_team",
        "signoff.business_unit",
        "task.reassign",
        "case.release",
        "document.review",
        "validation.override",
    }
)

# One valid request for every route of the case router: (method, path template, body).
ROUTES: list[tuple[str, str, dict | None]] = [
    ("GET", "/api/cases/{case_id}", None),
    ("GET", "/api/cases/{case_id}/tasks", None),
    ("POST", "/api/cases/{case_id}/tasks/{task_id}/answer", {"answer": "approved"}),
    ("POST", "/api/cases/{case_id}/release-review/issues/{issue_id}", {"action": "override"}),
    (
        "POST",
        "/api/cases/{case_id}/release-review/config/{key}",
        {"value": "x", "reason": "y"},
    ),
]
PATH_VALUES = {"case_id": "c12", "task_id": "any", "key": "any", "issue_id": "r1"}


def test_the_list_above_names_every_case_route() -> None:
    declared = {
        (method, route.path)
        for route in case_routes.router.routes
        if isinstance(route, APIRoute)
        for method in route.methods
    }
    assert declared == {(method, path) for method, path, _ in ROUTES}


@pytest.mark.parametrize("tenants", [(), (SES,)], ids=["no tenant", "another tenant"])
@pytest.mark.parametrize(("method", "path", "body"), ROUTES, ids=[f"{m} {p}" for m, p, _ in ROUTES])
def test_a_case_of_another_tenant_does_not_exist_on_any_route(
    method: str, path: str, body: dict | None, tenants: tuple[TenantInfo, ...]
) -> None:
    """ADR-0008: with every role and every permission, staff outside the tenant that owns the
    case get a 404 from every route, and nothing changes."""
    before = asyncio.run(_snapshot())
    client = client_for(LEAD, *EVERY_ROLE, permissions=EVERY_CODE, tenants=tenants)
    res = client.request(method, path.format(**PATH_VALUES), json=body)
    assert res.status_code == 404, res.text
    assert asyncio.run(_snapshot()) == before


async def _snapshot() -> object:
    from app.cases import get_case_source

    source = get_case_source()
    return (await source.cases(EVERYTHING), (await source.case_extras("c12")).release)


def test_the_super_tenant_still_sees_the_case() -> None:
    lead = client_for(LEAD, L, tenants=(MCKESSON,))
    assert lead.get("/api/cases/c04", params={"role": L.value}).status_code == 200


def test_an_action_permission_alone_does_not_open_a_case() -> None:
    """Every write returns what the page shows, so it needs the page's permission too."""
    held = frozenset({"signoff.business_unit", "task.reassign"})
    client = client_for(LEAD, L, permissions=held)
    res = client.post(
        "/api/cases/c13/tasks/c13-S02-9/answer",
        params={"role": L.value},
        json={"answer": "assign", "ownerId": "stf-sam"},
    )
    assert res.status_code == 403
    still = client_for(LEAD, L).get("/api/cases/c13", params={"role": L.value}).json()
    assert still["case"]["owner"] is None


# ── what is logged ────────────────────────────────────────────────────────────────────────────

MARK = "ZX-PRIVATE-7731"
CONFIG_KEY, CONFIG_VALUE = "gpo", "Not required"


def test_nothing_a_person_writes_reaches_the_logs() -> None:
    """ADR-0005: notes, reasons and values are never logged, whether the call is taken or
    refused. Each free-text field of each write carries a marker; no log line may hold it."""
    sales = client_for(SALES, SALES_ROLE)
    lead = client_for(LEAD, L)
    with capture_logs() as logs:
        taken = [
            sales.post(
                "/api/cases/c12/release-review/issues/r1",
                json={"action": "override", "note": MARK},
            ).status_code,
            sales.post(
                f"/api/cases/c12/release-review/config/{CONFIG_KEY}",
                json={"value": CONFIG_VALUE, "reason": MARK},
            ).status_code,
        ]
        refused = [
            # A task that is not there, an answer the task does not have, a value in the answer.
            lead.post(
                "/api/cases/c13/tasks/nope/answer",
                params={"role": L.value},
                json={"answer": "assign", "note": MARK},
            ).status_code,
            lead.post(
                "/api/cases/c13/tasks/c13-S02-9/answer",
                params={"role": L.value},
                json={"answer": "nope", "note": MARK, "values": {"field": MARK}},
            ).status_code,
            sales.post(
                "/api/cases/c12/release-review/issues/r1",
                json={"action": "override", "note": MARK},
            ).status_code,
        ]
    assert taken == [200] * len(taken)
    assert all(status >= 400 for status in refused)
    assert logs, "the routes log what they did"
    assert MARK not in repr(logs)


@pytest.mark.parametrize(
    ("reason", "status"),
    [
        ("task_not_open", 409),
        ("not_your_case", 403),
        ("not_supported", 501),
        ("note_required", 422),
    ],
)
def test_every_action_route_maps_a_refusal_the_same_way(reason: str, status: int) -> None:
    assert case_routes._refusal_status(reason) == status


def test_a_source_hands_over_only_the_cases_of_the_scope() -> None:
    from app.cases.mock_source import MockCaseSource
    from mckesson_db.access import tenant_scope
    from mckesson_db.constants import SES_TENANT_UID

    source = MockCaseSource()
    everything = asyncio.run(source.cases(EVERYTHING))
    assert everything
    assert asyncio.run(source.cases(tenant_scope([]))) == []
    only_ses = asyncio.run(source.cases(tenant_scope([SES_TENANT_UID])))
    assert {c.tenant_uid for c in only_ses} <= {SES_TENANT_UID}
    assert len(only_ses) < len(everything)


def test_the_page_and_the_proxy_ask_for_the_same_answer_permissions() -> None:
    from app.cases.tasks import ANSWER_PERMISSIONS
    from app.routes.workflow import ACT_PERMISSIONS

    assert set(ANSWER_PERMISSIONS) == set(ACT_PERMISSIONS)
