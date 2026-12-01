"""POST /debug/reseed — operator recovery for in-memory drift.

Wipes _SESSION_STORE, _SUBMISSION_INDEX, _UPLOAD_STORE and re-applies the
demo seed fixtures so a facilitator can recover the deployed dev env
without restarting the Container App. DEMO_MODE-gated (conditional
router registration + per-handler 404) and JWT-required.
"""

from __future__ import annotations

from collections.abc import Iterator
from datetime import UTC, datetime

import pytest
from app.data import customers_store
from app.devtools import demo_seed
from app.limiter import limiter
from app.main import create_app
from app.routes import documents as documents_module
from app.workflow import state_machine
from fastapi.testclient import TestClient


# Mirrors test_debug_controls.py's posture — the file-wide conftest
# autouse fixture delenvs DEMO_MODE, so we set it back on here so the
# conditional debug-router registration in main.py picks the route up.
@pytest.fixture(autouse=True)
def _enable_demo_mode(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DEMO_MODE", "true")


@pytest.fixture(autouse=True)
def _reset_limiter() -> Iterator[None]:
    limiter.reset()
    yield
    limiter.reset()


@pytest.fixture(autouse=True)
def _clear_upload_store() -> Iterator[None]:
    documents_module._UPLOAD_STORE.clear()
    yield
    documents_module._UPLOAD_STORE.clear()


@pytest.fixture(autouse=True)
def _clear_session_store() -> Iterator[None]:
    state_machine._SESSION_STORE.clear()
    state_machine._SUBMISSION_INDEX.clear()
    yield
    state_machine._SESSION_STORE.clear()
    state_machine._SUBMISSION_INDEX.clear()


# Fixture-file order from apps/bff-customer/src/app/data/seed_sessions.json.
# Pinned here so the response-order assertion fails loudly if the
# fixture's lifecycle mix is re-ordered without updating the test.
_EXPECTED_CUSTOMER_IDS_IN_FIXTURE_ORDER = [
    "cust-patel-ophthalmology",
    "cust-midwest-health-alliance",
    "cust-novamed-gpo",
    "cust-riverside-care",
    "cust-horizon-medical-supply",
]


def test_reseed_wipes_prior_state_and_applies_seed_fixtures(
    mock_jwt_headers: dict[str, str],
) -> None:
    # Plant a stray session + stray upload that wouldn't survive a
    # fresh container boot, then reseed. Both must be gone and the
    # five seed fixtures must be present.
    state_machine._SESSION_STORE["cust-stray"] = state_machine._SessionRecord(
        customer_id="cust-stray", user_id="user-other"
    )
    documents_module._UPLOAD_STORE["upl-stray"] = documents_module._UploadRecord(
        upload_id="upl-stray",
        user_id="user-other",
        customer_id="cust-stray",
        filename="stray.pdf",
        content_type="application/pdf",
        size_bytes=0,
        created_at=datetime.now(UTC),
        forced_outcome=None,
    )

    with TestClient(create_app()) as client:
        r = client.post("/debug/reseed", headers=mock_jwt_headers)

    assert r.status_code == 200, r.text
    body = r.json()
    assert body["sessionsSeeded"] == len(_EXPECTED_CUSTOMER_IDS_IN_FIXTURE_ORDER)
    assert body["uploadsCleared"] == 1
    assert "cust-stray" not in state_machine._SESSION_STORE
    assert documents_module._UPLOAD_STORE == {}
    assert set(state_machine._SESSION_STORE.keys()) == set(_EXPECTED_CUSTOMER_IDS_IN_FIXTURE_ORDER)


def test_reseed_returns_customer_ids_in_fixture_order(
    mock_jwt_headers: dict[str, str],
) -> None:
    # Fixture order matches the FE narrative in
    # apps/web-customer/src/lib/internal/mockCustomerReview.ts — sorted/alphabetic
    # would diff-stable but obscure the intended pipeline display order.
    with TestClient(create_app()) as client:
        r = client.post("/debug/reseed", headers=mock_jwt_headers)

    assert r.status_code == 200, r.text
    assert r.json()["customerIds"] == _EXPECTED_CUSTOMER_IDS_IN_FIXTURE_ORDER


def test_reseed_404s_when_demo_mode_off(
    monkeypatch: pytest.MonkeyPatch, mock_jwt_headers: dict[str, str]
) -> None:
    # Override the file-level autouse so create_app() sees DEMO_MODE off;
    # the conditional include_router skip in main.py means the route is
    # absent from the ASGI app — FastAPI returns 404 by construction
    # before any handler-level gate has a chance to fire.
    monkeypatch.delenv("DEMO_MODE", raising=False)
    with TestClient(create_app()) as client:
        r = client.post("/debug/reseed", headers=mock_jwt_headers)
    assert r.status_code == 404


def test_reseed_requires_auth() -> None:
    # No Authorization header — same 401 contract as every other
    # protected route. The 404 gate runs after auth dependency
    # resolution, so unauthenticated probes get 401 even under DEMO_MODE.
    with TestClient(create_app()) as client:
        r = client.post("/debug/reseed")
    assert r.status_code == 401


def test_reseed_is_idempotent(mock_jwt_headers: dict[str, str]) -> None:
    # Two consecutive calls produce the same _SESSION_STORE end state
    # (same customer_ids, same submission_ids re-minted from scratch
    # because apply_seeded_sessions clears + walks). uploads_cleared
    # differs between calls (first sees zero, since nothing has
    # uploaded after a reseed) but the seeded state itself is stable.
    with TestClient(create_app()) as client:
        first = client.post("/debug/reseed", headers=mock_jwt_headers)
        first_keys = list(state_machine._SESSION_STORE.keys())
        second = client.post("/debug/reseed", headers=mock_jwt_headers)
        second_keys = list(state_machine._SESSION_STORE.keys())

    assert first.status_code == 200
    assert second.status_code == 200
    assert first_keys == second_keys
    assert first.json()["customerIds"] == second.json()["customerIds"]


def test_reseed_pins_every_seeded_record(mock_jwt_headers: dict[str, str]) -> None:
    # Defends the integration of /debug/reseed with the pinned-eviction
    # guard (state_machine._evict_expired skips pinned records). A
    # reseed produced via the HTTP surface should leave records in the
    # same shape as a boot-time seed.
    with TestClient(create_app()) as client:
        r = client.post("/debug/reseed", headers=mock_jwt_headers)
    assert r.status_code == 200
    assert state_machine._SESSION_STORE
    assert all(record.pinned for record in state_machine._SESSION_STORE.values())


def test_reseed_emits_loud_warning_with_actor_and_counts(
    caplog: pytest.LogCaptureFixture, mock_jwt_headers: dict[str, str]
) -> None:
    # Mirrors the startup posture for DEMO_SEED / DEBUG_CONTROLS / MOCK_AUTH —
    # any state-defacing affordance should leave a loud, human-readable
    # breadcrumb so log scans for "not production-safe" surface every
    # reseed invocation alongside the boot-time warnings.
    import logging

    caplog.set_level(logging.WARNING, logger="app.devtools.debug")
    with TestClient(create_app()) as client:
        r = client.post("/debug/reseed", headers=mock_jwt_headers)
    assert r.status_code == 200

    reseed_records = [rec for rec in caplog.records if "DEBUG RESEED" in rec.getMessage()]
    assert reseed_records, "expected a DEBUG RESEED warning line"
    message = reseed_records[0].getMessage()
    assert "not production-safe" in message
    # Actor + counts are structured kwargs on the same log record.
    assert "user-qa" in message
    assert "sessions_seeded" in message


def test_reseed_resets_customers_store_verifications(
    mock_jwt_headers: dict[str, str],
) -> None:
    # /validation upserts engine-derived verification records into
    # customers_store._STORE — those drift the customer record away
    # from its boot-time fixture shape and survived a sessions-only
    # reseed in the first cut of this endpoint. Confirm the reseed
    # now reverts customer-record drift too so the post-call state
    # matches what a Container App restart would produce.
    from shared_api.schemas import (
        RegulatoryVerificationRecord,
        VerificationStatusEnum,
        VerificationTypeEnum,
    )

    customers_store._ensure_seeded()
    customers_store._STORE["cust-patel-ophthalmology"].verifications.append(
        RegulatoryVerificationRecord(
            id="verif-drift-marker",
            type=VerificationTypeEnum.dea,
            status=VerificationStatusEnum.warning,
            details="planted by test — should not survive reseed",
        )
    )
    assert any(
        v.id == "verif-drift-marker"
        for v in customers_store._STORE["cust-patel-ophthalmology"].verifications
    )

    with TestClient(create_app()) as client:
        r = client.post("/debug/reseed", headers=mock_jwt_headers)
    assert r.status_code == 200

    assert not any(
        v.id == "verif-drift-marker"
        for v in customers_store._STORE["cust-patel-ophthalmology"].verifications
    )


def test_reseed_walks_module_flag_independent_of_seed_if_enabled_gate(
    monkeypatch: pytest.MonkeyPatch, mock_jwt_headers: dict[str, str]
) -> None:
    # `demo_seed.ENABLED` gates the lifespan-hook entrypoint
    # (seed_if_enabled). The reseed endpoint must call
    # apply_seeded_sessions() directly so it ignores that flag — a
    # facilitator clicking reseed shouldn't need to also flip a module
    # flag that's only there to keep the test session's process clean.
    monkeypatch.setattr(demo_seed, "ENABLED", False)
    with TestClient(create_app()) as client:
        r = client.post("/debug/reseed", headers=mock_jwt_headers)
    assert r.status_code == 200
    assert state_machine._SESSION_STORE
