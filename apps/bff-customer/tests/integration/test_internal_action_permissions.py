"""MPL-351 AC2: each reviewer action needs its own permission, not just any reviewer code.

``POST /onboarding/{id}/action`` is open to anyone holding at least one of the codes in
``ACTION_PERMISSION``; the handler then requires the code of the SUBMITTED action. The real app, the
real interceptor and the real permission reads, on PostgreSQL: one staff user per code, each in a
test role holding that code alone. The codes are the matrix's (``mckesson_db.permission_matrix``).
"""

from __future__ import annotations

import uuid
from typing import Any

import pytest
from app.db.engine import get_engine  # noqa: F401  (the engine the fixtures use)
from app.routes.onboarding import ACTION_PERMISSION
from app.workflow import state_machine
from app.workflow.state_machine import OnboardingStep
from fastapi import FastAPI
from mckesson_db.permission_matrix import ACTIONS, ROLES
from session_login.backend import SessionCoreBackend
from structlog.testing import capture_logs

from tests.integration.db_fixtures import (  # noqa: F401  (fixtures used by this module)
    FakeOkta,
    _user,
    backend,
    db,
    migrated,
    okta,
    pytestmark,
    rsa_key,
    signing,
)
from tests.integration.test_role_matrix_routes import (  # noqa: F401  (fixture + helpers)
    _client,
    _load_matrix,
    _sign_in_customer,
    _sign_in_staff,
    app_with_db_sessions,
)

BODIES: dict[str, dict[str, Any]] = {
    "approve": {"actionType": "approve", "note": "ok"},
    "request_info": {"actionType": "request_info", "note": "need the W-9"},
    "place_hold": {"actionType": "place_hold", "note": "pending diligence"},
    "override_warning": {
        "actionType": "override_warning",
        "note": "reviewed",
        "verificationId": "verif-1",
    },
}


def _seed_submitted(user_id: str) -> str:
    customer_id = f"cust-{uuid.uuid4().hex[:8]}"
    state_machine.get_or_create(customer_id, user_id)
    for step in ("verify", "documents", "review", "submitted"):
        state_machine.advance(customer_id, user_id, OnboardingStep(step))
    submission_id = state_machine._SESSION_STORE[customer_id].submission_id
    assert submission_id is not None
    return submission_id


async def _staff_holding_only(
    backend: SessionCoreBackend,  # noqa: F811
    okta: FakeOkta,  # noqa: F811
    code: str,
) -> tuple[str, str]:
    """A signed-in staff user whose one role holds exactly ``code``: (cookie, the id the handler
    sees as ``user.user_id``, which owns the submissions seeded for it)."""
    local = f"only-{code.replace('.', '-')}"
    uid = await _user(email=f"{local}@mck.test", role=f"only.{code}")
    return await _sign_in_staff(backend, okta, f"{local}@mck.test"), str(uid)


def _codes() -> list[str]:
    return sorted(set(ACTION_PERMISSION.values()))


def test_the_proposed_mapping_uses_codes_of_the_matrix() -> None:
    assert set(ACTION_PERMISSION.values()) <= set(ACTIONS)
    assert {a.value for a in ACTION_PERMISSION} == set(BODIES)
    # Every code is held by some role of the matrix, so no action is unreachable.
    for code in _codes():
        assert any(code in codes for codes in ROLES.values())


@pytest.mark.asyncio
@pytest.mark.parametrize("action", sorted(BODIES))
async def test_each_action_needs_its_own_permission(
    app_with_db_sessions: FastAPI,  # noqa: F811
    backend: SessionCoreBackend,  # noqa: F811
    okta: FakeOkta,  # noqa: F811
    action: str,
) -> None:
    own = next(code for a, code in ACTION_PERMISSION.items() if a.value == action)
    await _load_matrix({f"only.{code}": frozenset({code}) for code in _codes()})
    users = {code: await _staff_holding_only(backend, okta, code) for code in _codes()}

    for code, (cookie, idp_id) in users.items():
        submission_id = _seed_submitted(idp_id)
        async with _client(app_with_db_sessions, cookie) as client:
            with capture_logs() as logs:
                response = await client.post(
                    f"/onboarding/{submission_id}/action", json=BODIES[action]
                )
        denied = [e for e in logs if e["event"] == "access_denied"]
        if code == own:
            assert response.status_code == 200, (action, code, response.text)
            assert denied == []
            continue
        assert response.status_code == 403, (action, code, response.text)
        assert set(response.json()["error"]) == {"code", "message", "reference"}
        assert len(denied) == 1, denied
        assert denied[0]["reason"] == "missing_permission"
        assert denied[0]["required"] == [own]
        assert denied[0]["needs"] == "action"
        assert denied[0]["route"] == "/onboarding/{submission_id}/action"
        assert denied[0]["method"] == "POST"
        assert "note" not in repr(denied[0]) and BODIES[action]["note"] not in repr(logs)
        # Nothing changed: the refused action left no audit entry.
        record = state_machine.get_by_submission_id(submission_id, idp_id)
        assert record is not None and record.audit_log == []


@pytest.mark.asyncio
async def test_invalid_action_type_is_still_422(
    app_with_db_sessions: FastAPI,  # noqa: F811
    backend: SessionCoreBackend,  # noqa: F811
    okta: FakeOkta,  # noqa: F811
) -> None:
    await _load_matrix({f"only.{code}": frozenset({code}) for code in _codes()})
    cookie, idp_id = await _staff_holding_only(backend, okta, "document.review")
    submission_id = _seed_submitted(idp_id)
    async with _client(app_with_db_sessions, cookie) as client:
        with capture_logs() as logs:
            response = await client.post(
                f"/onboarding/{submission_id}/action",
                json={"actionType": "delete_everything", "note": "x"},
            )
    assert response.status_code == 422
    assert [e for e in logs if e["event"] == "access_denied"] == []


@pytest.mark.asyncio
async def test_per_action_check_reads_no_second_permission_query(
    app_with_db_sessions: FastAPI,  # noqa: F811
    backend: SessionCoreBackend,  # noqa: F811
    okta: FakeOkta,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app import authz_wiring

    await _load_matrix({f"only.{code}": frozenset({code}) for code in _codes()})
    cookie, idp_id = await _staff_holding_only(backend, okta, "signoff.business_unit")
    submission_id = _seed_submitted(idp_id)

    calls = 0
    wrapped = authz_wiring.AppPermissionSource.codes_for

    async def counting(self: object, caller: object) -> frozenset[str] | None:
        nonlocal calls
        calls += 1
        return await wrapped(self, caller)  # type: ignore[arg-type]

    monkeypatch.setattr(authz_wiring.AppPermissionSource, "codes_for", counting)
    async with _client(app_with_db_sessions, cookie) as client:
        allowed = await client.post(f"/onboarding/{submission_id}/action", json=BODIES["approve"])
        assert allowed.status_code == 200 and calls == 1
        calls = 0
        refused = await client.post(
            f"/onboarding/{submission_id}/action", json=BODIES["place_hold"]
        )
        assert refused.status_code == 403 and calls == 1


@pytest.mark.asyncio
async def test_staff_work_a_case_a_customer_owns(
    app_with_db_sessions: FastAPI,  # noqa: F811
    backend: SessionCoreBackend,  # noqa: F811
    okta: FakeOkta,  # noqa: F811
) -> None:
    """A real case belongs to the customer, not to the reviewer: staff holding the action's
    permission must be able to read it and act on it (they used to get 404 outside DEMO_MODE)."""
    # A reviewer role: may open a case (queue.view_own) and approve it (signoff.business_unit).
    await _load_matrix({"reviewer.test": frozenset({"queue.view_own", "signoff.business_unit"})})
    owner = f"00u-owner-{uuid.uuid4().hex[:8]}"
    await _user(email=f"{owner}@clinic.test", user_type="external", uid=owner, primary=True)
    submission_id = _seed_submitted(owner)
    staff_uid = await _user(email="reviewer@mck.test", role="reviewer.test")
    cookie = await _sign_in_staff(backend, okta, "reviewer@mck.test")
    staff_id = str(staff_uid)

    async with _client(app_with_db_sessions, cookie) as client:
        status = await client.get(f"/onboarding/{submission_id}/status")
        assert status.status_code == 200, status.text
        acted = await client.post(f"/onboarding/{submission_id}/action", json=BODIES["approve"])
        assert acted.status_code == 200, acted.text
        missing = await client.get("/onboarding/does-not-exist/status")
        assert missing.status_code == 404

    record = state_machine.get_by_submission_id(submission_id, owner)
    assert record is not None and record.approved_at is not None
    # The audit entry names the reviewer who acted, not the customer who owns the case.
    assert [entry.actor_user_id for entry in record.audit_log] == [staff_id]


@pytest.mark.asyncio
async def test_customers_still_see_only_their_own_case_and_cannot_act(
    app_with_db_sessions: FastAPI,  # noqa: F811
    backend: SessionCoreBackend,  # noqa: F811
    okta: FakeOkta,  # noqa: F811
) -> None:
    await _load_matrix({f"only.{code}": frozenset({code}) for code in _codes()})
    mine, other = (f"00u-cust-{uuid.uuid4().hex[:8]}" for _ in range(2))
    cookies = {}
    for uid in (mine, other):
        await _user(email=f"{uid}@clinic.test", user_type="external", uid=uid, primary=True)
        cookies[uid] = await _sign_in_customer(backend, okta, uid, f"{uid}@clinic.test")
    submission_id = _seed_submitted(mine)

    async with _client(app_with_db_sessions, cookies[mine]) as client:
        assert (await client.get(f"/onboarding/{submission_id}/status")).status_code == 200
        approve = await client.post(f"/onboarding/{submission_id}/action", json=BODIES["approve"])
        assert approve.status_code == 403
    async with _client(app_with_db_sessions, cookies[other]) as client:
        assert (await client.get(f"/onboarding/{submission_id}/status")).status_code == 404
