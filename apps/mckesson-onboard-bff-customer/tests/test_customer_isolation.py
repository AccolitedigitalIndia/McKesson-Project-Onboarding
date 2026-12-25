"""A customer sees only their own customer's data (Epic E5, MPL-351: AC4 and AC6).

Customer access is enforced when a database is configured; here the link table is faked and the
enforcement switched on, as in test_me_and_access.py.
"""

from __future__ import annotations

import time
from typing import Any

import jwt
import pytest
from app import access
from app.data import customer_repo
from app.data.customer_repo import CustomerLink
from app.data.fixtures import load_customers
from app.main import app
from fastapi.routing import APIRoute
from fastapi.testclient import TestClient

PATEL = "cust-patel-ophthalmology"
MIDWEST = "cust-midwest-health-alliance"
PDF = b"%PDF-1.4\n1 0 obj\n<<>>\nendobj\ntrailer\n<<>>\n%%EOF\n"


class FakeLinks:
    def __init__(self) -> None:
        self.by_sub: dict[str, CustomerLink] = {}

    async def get_link_for_sub(self, sub: str) -> CustomerLink | None:
        return self.by_sub.get(sub)

    async def claim_invite(self, sub: str, email: str) -> CustomerLink | None:
        return None


@pytest.fixture
def links(monkeypatch: pytest.MonkeyPatch) -> FakeLinks:
    fake = FakeLinks()
    monkeypatch.setattr(customer_repo, "get_link_for_sub", fake.get_link_for_sub)
    monkeypatch.setattr(customer_repo, "claim_invite", fake.claim_invite)
    monkeypatch.setattr(access, "enforcement_enabled", lambda: True)
    fake.by_sub["00u-patel"] = CustomerLink(PATEL, "Patel Ophthalmology", "owner")
    fake.by_sub["00u-midwest"] = CustomerLink(MIDWEST, "Midwest Health Alliance", "owner")
    return fake


def _headers(secret: str, sub: str, groups: list[str] | None = None) -> dict[str, str]:
    now = int(time.time())
    claims = {
        "iss": "https://mock.okta.example/oauth2/default",
        "sub": sub,
        "aud": "api://default",
        "exp": now + 3600,
        "iat": now,
        "groups": groups or ["onboarding:user"],
        "email": f"{sub}@clinic.test",
        "org_id": "org-mock-001",
    }
    return {"Authorization": f"Bearer {jwt.encode(claims, secret, algorithm='HS256')}"}


def _patel() -> Any:
    return next(c for c in load_customers() if c.id == PATEL)


def _upload(client: TestClient, headers: dict[str, str], customer_id: str | None) -> Any:
    data = {"customer_id": customer_id} if customer_id is not None else {}
    return client.post(
        "/documents/upload",
        headers=headers,
        data=data,
        files={"file": ("w9.pdf", PDF, "application/pdf")},
    )


# ── uploads ──────────────────────────────────────────────────────────────────────────────────


def test_an_upload_for_the_callers_own_customer_is_accepted(
    links: FakeLinks, mock_jwt_secret: str
) -> None:
    with TestClient(app) as client:
        response = _upload(client, _headers(mock_jwt_secret, "00u-patel"), PATEL)
    assert response.status_code in (200, 201, 202), response.text


def test_an_upload_for_another_customer_is_refused(links: FakeLinks, mock_jwt_secret: str) -> None:
    with TestClient(app) as client:
        response = _upload(client, _headers(mock_jwt_secret, "00u-midwest"), PATEL)
    assert response.status_code == 404


def test_an_upload_does_not_reveal_whether_a_customer_exists(
    links: FakeLinks, mock_jwt_secret: str
) -> None:
    """Another customer's id and an id nobody holds get the same answer."""
    headers = _headers(mock_jwt_secret, "00u-midwest")
    with TestClient(app) as client:
        other = _upload(client, headers, PATEL)
        missing = _upload(client, headers, "cust-does-not-exist")
    assert (other.status_code, other.json()) == (missing.status_code, missing.json())


# ── lookups: the answer must not depend on another customer's data ───────────────────────────


def _strip_time(body: dict[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in body.items() if k not in ("checked_at", "checkedAt")}


def test_a_dea_lookup_does_not_reveal_another_customers_name(
    links: FakeLinks, mock_jwt_secret: str
) -> None:
    patel = _patel()
    dea = patel.business_info.dea
    with TestClient(app) as client:
        own = client.get(f"/brokers/dea/{dea}", headers=_headers(mock_jwt_secret, "00u-patel"))
        other = client.get(f"/brokers/dea/{dea}", headers=_headers(mock_jwt_secret, "00u-midwest"))
        unknown = client.get(
            "/brokers/dea/ZZ0000000", headers=_headers(mock_jwt_secret, "00u-midwest")
        )
    assert own.json()["registrantName"] == patel.business_info.legal_name
    assert patel.business_info.legal_name not in other.text
    # to someone else, a customer's DEA looks like any identifier nobody holds
    assert _strip_time(other.json()) == _strip_time({**unknown.json(), "licenseNumber": dea})


def test_an_accreditation_lookup_looks_the_same_for_another_customers_npi(
    links: FakeLinks, mock_jwt_secret: str
) -> None:
    npi = _patel().business_info.npi
    with TestClient(app) as client:
        other = client.get(
            f"/brokers/accreditation/{npi}", headers=_headers(mock_jwt_secret, "00u-midwest")
        )
        unknown = client.get(
            "/brokers/accreditation/0000000000", headers=_headers(mock_jwt_secret, "00u-midwest")
        )
    assert _strip_time(other.json()) == _strip_time({**unknown.json(), "npi": npi})


def test_a_customer_still_gets_their_own_fixture_answer(
    links: FakeLinks, mock_jwt_secret: str
) -> None:
    npi = _patel().business_info.npi
    with TestClient(app) as client:
        own = client.get(
            f"/brokers/accreditation/{npi}", headers=_headers(mock_jwt_secret, "00u-patel")
        )
        other = client.get(
            f"/brokers/accreditation/{npi}", headers=_headers(mock_jwt_secret, "00u-midwest")
        )
    assert own.status_code == 200
    assert own.json()["expiresOn"] != other.json()["expiresOn"]  # own sees the fixture record


def test_staff_see_every_customers_lookup(links: FakeLinks, mock_jwt_secret: str) -> None:
    patel = _patel()
    staff = _headers(mock_jwt_secret, "00u-staff", ["onboarding:admin"])
    with TestClient(app) as client:
        response = client.get(f"/brokers/dea/{patel.business_info.dea}", headers=staff)
    assert response.json()["registrantName"] == patel.business_info.legal_name


# ── reviewer actions are for staff ───────────────────────────────────────────────────────────

ACTION = {"actionType": "approve", "note": "LGTM"}


def test_a_customer_cannot_post_a_reviewer_action(links: FakeLinks, mock_jwt_secret: str) -> None:
    """Without this a customer owns their own submission, passes ownership and approves it."""
    with TestClient(app) as client:
        response = client.post(
            "/onboarding/sub-1/action", json=ACTION, headers=_headers(mock_jwt_secret, "00u-patel")
        )
    assert response.status_code == 403


def test_staff_can_reach_a_reviewer_action(links: FakeLinks, mock_jwt_secret: str) -> None:
    staff = _headers(mock_jwt_secret, "00u-staff", ["onboarding:admin"])
    with TestClient(app) as client:
        response = client.post("/onboarding/sub-unknown/action", json=ACTION, headers=staff)
    assert response.status_code == 404  # past the staff check; there is just no such submission


# ── a denial is explained and recorded (AC3) ─────────────────────────────────────────────────


def test_a_refused_customer_gets_the_envelope_and_the_denial_is_logged(
    links: FakeLinks, mock_jwt_secret: str
) -> None:
    from structlog.testing import capture_logs

    with TestClient(app) as client, capture_logs() as logs:
        response = client.get("/customers", headers=_headers(mock_jwt_secret, "00u-patel"))
    assert response.status_code == 403
    body = response.json()
    assert body["detail"] == "Forbidden"
    assert body["error"]["code"] == "access_denied"
    assert body["error"]["reference"] == response.headers["x-request-id"]
    denied = [e for e in logs if e["event"] == "access_denied"]
    assert [e["reason"] for e in denied] == ["not_staff"]


def test_a_cross_customer_refusal_is_logged_with_the_customer_id_only(
    links: FakeLinks, mock_jwt_secret: str
) -> None:
    from structlog.testing import capture_logs

    with TestClient(app) as client, capture_logs() as logs:
        response = client.get(
            f"/customer/{PATEL}", headers=_headers(mock_jwt_secret, "00u-midwest")
        )
    assert response.status_code == 404
    denied = [e for e in logs if e["event"] == "access_denied"]
    assert denied[0]["reason"] == "other_customer"
    assert denied[0]["customer_id"] == PATEL
    assert "@" not in repr(denied)  # no email


# ── every route that names a customer: another customer's id is a refusal ────────────────────


# The routes that name a customer, as (method, path template). The cases above are built for exactly
# these: a new route that takes a customer id fails `test_every_customer_scoped_route_is_covered`
# until it is added here and to `_requests_for`.
CUSTOMER_SCOPED = [
    ("GET", "/customer/{customer_id}"),
    ("GET", "/insights/{customer_id}"),
    ("GET", "/validation/{customer_id}"),
    ("POST", "/onboarding/save"),
    ("POST", "/onboarding/submit"),
    ("POST", "/documents/upload"),
]
# Routes that name a submission: owned by the caller's user (or open to staff), covered by
# itests/test_internal_action_permissions.py (a customer-owned case, staff, another
# customer).
SUBMISSION_SCOPED = [
    ("GET", "/onboarding/{submission_id}/status"),
    ("POST", "/onboarding/{submission_id}/action"),
]


def _names_a(route: APIRoute, *names: str) -> bool:
    """True if the route takes one of these names in its path, query, form or JSON body."""
    wanted = set(names)
    dependant = route.dependant
    params = [*dependant.path_params, *dependant.query_params, *dependant.body_params]
    if any(p.name in wanted for p in params):
        return True
    for param in dependant.body_params:  # a JSON body model with a customer id field
        model = getattr(getattr(param, "field_info", None), "annotation", None)
        fields = getattr(model, "model_fields", None) or {}
        aliases = {n for n, f in fields.items()} | {f.alias for f in fields.values() if f.alias}
        if aliases & wanted:
            return True
    return False


def test_every_customer_scoped_route_is_covered() -> None:
    """Read from the real routes, so a route added tomorrow cannot be forgotten."""
    customer = {
        (method, route.path)
        for route in app.routes
        if isinstance(route, APIRoute) and _names_a(route, "customer_id", "customerId")
        for method in route.methods
    }
    submission = {
        (method, route.path)
        for route in app.routes
        if isinstance(route, APIRoute) and _names_a(route, "submission_id", "submissionId")
        for method in route.methods
    }
    assert customer == set(CUSTOMER_SCOPED), sorted(customer ^ set(CUSTOMER_SCOPED))
    assert submission == set(SUBMISSION_SCOPED), sorted(submission ^ set(SUBMISSION_SCOPED))


def _requests_for(customer_id: str) -> list[tuple[str, str, dict[str, Any]]]:
    """Every route that takes a customer id, called for `customer_id`."""
    return [
        ("GET", f"/customer/{customer_id}", {}),
        ("GET", f"/insights/{customer_id}", {}),
        ("GET", f"/validation/{customer_id}", {}),
        (
            "POST",
            "/onboarding/save",
            {"json": {"customerId": customer_id, "step": "verify", "data": {}}},
        ),
        ("POST", "/onboarding/submit", {"json": {"customerId": customer_id}}),
        (
            "POST",
            "/documents/upload",
            {
                "data": {"customer_id": customer_id},
                "files": {"file": ("w9.pdf", PDF, "application/pdf")},
            },
        ),
    ]


@pytest.mark.parametrize("index", range(len(CUSTOMER_SCOPED)))
def test_another_customers_id_is_refused_and_looks_like_an_id_nobody_holds(
    links: FakeLinks, mock_jwt_secret: str, index: int
) -> None:
    headers = _headers(mock_jwt_secret, "00u-midwest")
    with TestClient(app) as client:
        method, path, kwargs = _requests_for(PATEL)[index]
        other = client.request(method, path, headers=headers, **kwargs)
        method, path, kwargs = _requests_for("cust-does-not-exist")[index]
        nobody = client.request(method, path, headers=headers, **kwargs)
    assert other.status_code == 404
    assert (other.status_code, other.json()) == (nobody.status_code, nobody.json())


@pytest.mark.parametrize("index", range(len(CUSTOMER_SCOPED)))
def test_the_callers_own_customer_is_not_refused(
    links: FakeLinks, mock_jwt_secret: str, index: int
) -> None:
    """The same call for their own customer is not turned away as someone else's. (A 404 can
    still be honest, e.g. submit with no onboarding session yet; the isolation refusal says
    "Customer not found".)"""
    with TestClient(app) as client:
        method, path, kwargs = _requests_for(PATEL)[index]
        response = client.request(
            method, path, headers=_headers(mock_jwt_secret, "00u-patel"), **kwargs
        )
    assert response.status_code not in (401, 403), (method, path, response.text)
    assert "Customer not found" not in response.text, (method, path)


# ── BFF-1: the staff routes of this BFF are for the super tenant only (ADR-0008) ───────────────


@pytest.fixture
def ps_only_staff(monkeypatch: pytest.MonkeyPatch) -> None:
    """Database mode on; the caller belongs to Provider Solutions, not to the super tenant."""
    import uuid

    from mckesson_db.access import TenantInfo

    class _Session:
        async def __aenter__(self) -> _Session:
            return self

        async def __aexit__(self, *exc: object) -> None:
            return None

    async def fake_load(session: Any, user_uid: Any) -> tuple[TenantInfo, ...]:
        ps = uuid.UUID("00000000-0000-0000-0000-000000020000")
        return (TenantInfo(uid=ps, code="PS", name="Provider Solutions"),)

    monkeypatch.setattr(access, "is_db_enabled", lambda: True)
    monkeypatch.setattr(access, "get_sessionmaker", lambda: lambda: _Session())
    monkeypatch.setattr(access, "load_staff_tenants", fake_load)


@pytest.mark.parametrize(
    ("method", "path"),
    [
        ("get", f"/customer/{PATEL}"),
        ("get", f"/validation/{PATEL}"),
        ("get", f"/insights/{PATEL}"),
        ("post", "/onboarding/save"),
        ("post", "/onboarding/submit"),
        ("upload", "/documents/upload"),
    ],
)
def test_staff_outside_the_super_tenant_are_refused_on_customer_routes(
    links: FakeLinks, ps_only_staff: None, mock_jwt_secret: str, method: str, path: str
) -> None:
    staff = _headers(mock_jwt_secret, "00u-staff", ["onboarding:admin"])
    with TestClient(app) as client:
        if method == "upload":
            response = _upload(client, staff, PATEL)
        elif method == "post":
            body = {"customerId": PATEL, "step": "intake", "data": {}}
            response = client.post(path, json=body, headers=staff)
        else:
            response = client.get(path, headers=staff)
    assert response.status_code == 404


@pytest.mark.parametrize(
    ("method", "path"),
    [
        ("get", "/customers"),
        ("get", "/onboarding/sub-1/status"),
        ("post", "/onboarding/sub-1/action"),
    ],
)
def test_staff_outside_the_super_tenant_are_refused_on_the_staff_routes(
    links: FakeLinks, ps_only_staff: None, mock_jwt_secret: str, method: str, path: str
) -> None:
    staff = _headers(mock_jwt_secret, "00u-staff", ["onboarding:admin"])
    with TestClient(app) as client:
        response = (
            client.post(path, json=ACTION, headers=staff)
            if method == "post"
            else client.get(path, headers=staff)
        )
    assert response.status_code == 403
