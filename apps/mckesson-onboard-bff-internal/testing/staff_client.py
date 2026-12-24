"""Helpers shared by the queue and Case Details tests: the mock staff, a client signed in as one
of them behind the real interceptor, and the fixture that resets the mock case source.

Author: Mehzabeen Malik
"""

from __future__ import annotations

import uuid
from collections.abc import Iterator
from datetime import date

import pytest
from app.cases import reset_case_source
from app.deps import StaffContext, current_staff, view_store
from app.routes import cases as case_routes
from app.routes import queue as queue_routes
from app.view_state import ViewStore, read_view_role, reset_memory_views
from authz_core import Caller, Interceptor, assert_routes_declared
from fastapi import Depends, FastAPI, Request
from fastapi.testclient import TestClient
from mckesson_db.access import TenantInfo
from mckesson_db.constants import (
    PROVIDER_SOLUTIONS_TENANT_UID,
    SES_TENANT_UID,
    SUPER_TENANT_UID,
    UserType,
)
from mckesson_db.permission_matrix import ROLES
from shared_api import StaffRole

TODAY = date(2026, 12, 4)

# Staff of the mock case fixture (src/app/cases/mock_cases.json), by the email they sign in with.
SPECIALIST = "onboarding.specialist@mckesson.example"
LEAD = "onboarding.lead@mckesson.example"
SALES = "account.manager@mckesson.example"
MDM = "mdm.specialist@mckesson.example"
CREDIT = "underwriting@mckesson.example"
GPO = "gpo.specialist@mckesson.example"
DUAL = "lead.and.specialist@mckesson.example"


@pytest.fixture
def fresh_cases(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """The mock case source, starting from its fixture. A test module of the queue or the case
    pages asks for it with `pytestmark = pytest.mark.usefixtures("fresh_cases")`."""
    monkeypatch.setenv("ENVIRONMENT", "local")
    monkeypatch.delenv("CASE_SOURCE", raising=False)
    reset_case_source()  # each test starts from the fixture
    yield
    reset_case_source()


class _SignedIn:
    """The caller resolver of these tests: one signed-in staff member, no cookie and no database.
    The real one (app.authz_wiring, with its 401s and the Origin check) is exercised for every
    route of the app, these included, by test_direct_api_calls.py and test_authz_matrix.py."""

    def __init__(self, user_uid: uuid.UUID) -> None:
        self._caller = Caller(
            user_uid=user_uid,
            user_type=UserType.INTERNAL.value,
            tenant_uids=frozenset(),
            session_uid=None,
            idp_user_id="00u-test",
            trusted_service=False,
        )

    async def resolve(self, request: Request, *, trusted_only: bool) -> Caller:
        return self._caller


class _Held:
    """The permission source of these tests: the codes the real matrix gives the caller's roles."""

    def __init__(self, codes: frozenset[str]) -> None:
        self._codes = codes

    async def codes_for(self, caller: Caller) -> frozenset[str] | None:
        return self._codes


PS = TenantInfo(uid=PROVIDER_SOLUTIONS_TENANT_UID, code="PS", name="Provider Solutions")
SES = TenantInfo(uid=SES_TENANT_UID, code="SES", name="SES")
MCKESSON = TenantInfo(uid=SUPER_TENANT_UID, code="MCK", name="McKesson")


def client_for(
    email: str,
    *roles: StaffRole,
    permissions: frozenset[str] | None = None,
    tenants: tuple[TenantInfo, ...] = (PS,),
) -> TestClient:
    """The queue routes behind the real interceptor, for a staff member an administrator gave
    `roles` to. Their permissions are what the matrix (mckesson_db.permission_matrix) says, and
    they work in Provider Solutions, the tenant that owns the mock cases, unless `tenants` says
    otherwise."""
    user_uid = uuid.uuid4()
    groups = tuple(sorted(r.value for r in roles))
    codes = frozenset().union(*(ROLES[g] for g in groups)) if permissions is None else permissions
    app = FastAPI(
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
        dependencies=[Depends(Interceptor(_SignedIn(user_uid), _Held(codes)))],
    )
    app.include_router(queue_routes.router)
    app.include_router(case_routes.router)
    assert_routes_declared(app)
    reset_memory_views()
    caller = _SignedIn(user_uid)._caller

    # The saved choice of dashboard role is kept in memory here (no session row, no database).
    async def staff() -> StaffContext:
        return StaffContext(
            user_uid=user_uid,
            email=email,
            name="Staff Person",
            groups=groups,
            permissions=tuple(sorted(codes)),
            tenants=tenants,
            view_role=await read_view_role(None, user_uid, None),
        )

    app.dependency_overrides[current_staff] = staff
    app.dependency_overrides[view_store] = lambda: ViewStore(None, caller)
    return TestClient(app, follow_redirects=False)


def tab(queue: dict, tab_id: str) -> list[str]:
    return next(t["caseIds"] for t in queue["tabs"] if t["id"] == tab_id)


def case(queue: dict, case_id: str) -> dict:
    return next(c for c in queue["cases"] if c["id"] == case_id)
