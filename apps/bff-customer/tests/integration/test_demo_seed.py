"""Demo session seeding — fixture-driven (option 2).

Exercises the lifespan hook end-to-end (TestClient triggers `lifespan` on
context entry) so the SEED_DEMO_SESSIONS gating + the JSON loader + the
state-machine writes are all in scope.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from app.devtools import demo_seed
from app.main import create_app
from app.workflow import state_machine
from fastapi.testclient import TestClient


def test_seed_off_by_default_leaves_store_empty(
    mock_jwt_headers: dict[str, str],
) -> None:
    # Conftest sets demo_seed.ENABLED=False so the test process never
    # seeds by default. Patel's read should still resolve, with no
    # submission.
    with TestClient(create_app()) as client:
        r = client.get("/customer/cust-patel-ophthalmology", headers=mock_jwt_headers)
    assert r.status_code == 200
    assert r.json()["currentSubmission"] is None
    assert state_machine._SESSION_STORE == {}


def test_seed_populates_expected_lifecycle_mix(
    monkeypatch: pytest.MonkeyPatch, mock_jwt_headers: dict[str, str]
) -> None:
    # Re-enable the seed for this test only — autouse disable in conftest
    # runs first, so this monkeypatch wins for the duration.
    #
    # Pinned mix matches the FE mock narrative in
    # `apps/web-customer/src/lib/internal/mockCustomerReview.ts`: three customers
    # mid-wizard (patel/midwest/riverside), one in review (novamed), one
    # approved (horizon). `currentSubmission` is None for pre-submit
    # sessions because no submission_id exists yet.
    monkeypatch.setattr(demo_seed, "ENABLED", True)
    with TestClient(create_app()) as client:
        r = client.get("/customers", headers=mock_jwt_headers)
    assert r.status_code == 200
    by_id = {c["id"]: c["currentSubmission"] for c in r.json()}

    # Pre-submit: session exists in the state machine but no
    # submission_id, so /customers projects currentSubmission as None.
    assert by_id["cust-patel-ophthalmology"] is None
    assert by_id["cust-midwest-health-alliance"] is None
    assert by_id["cust-riverside-care"] is None

    novamed = by_id["cust-novamed-gpo"]
    assert novamed is not None
    assert novamed["status"] == "in_review"  # request_info shifts status
    assert novamed["approvedAt"] is None

    horizon = by_id["cust-horizon-medical-supply"]
    assert horizon is not None
    assert horizon["status"] == "approved"
    assert horizon["approvedAt"] is not None


def test_seed_clears_prior_store_on_each_startup(
    monkeypatch: pytest.MonkeyPatch, mock_jwt_headers: dict[str, str]
) -> None:
    # Plant a stray session under a different user_id, then seed — the
    # apply path clears `_SESSION_STORE` first so a stale dev session
    # from a previous run can't shadow the fresh seeded record.
    state_machine._SESSION_STORE["cust-stray"] = state_machine._SessionRecord(
        customer_id="cust-stray", user_id="user-other"
    )
    monkeypatch.setattr(demo_seed, "ENABLED", True)
    with TestClient(create_app()):
        pass
    assert "cust-stray" not in state_machine._SESSION_STORE


def test_seed_skips_outside_dev_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    # Defense-in-depth: even with ENABLED=True, the seed must refuse to
    # plant fake data outside ENVIRONMENT=local|development|dev. Mirrors
    # the `_require_safe_prod_config` posture for MOCK_AUTH/DEMO_MODE.
    monkeypatch.setattr(demo_seed, "ENABLED", True)
    monkeypatch.setenv("ENVIRONMENT", "staging")
    # MOCK_AUTH would crash _require_safe_prod_config in staging, so unset
    # for this test — we're isolating the seed-side guard.
    monkeypatch.delenv("MOCK_AUTH", raising=False)

    demo_seed.seed_if_enabled()
    assert state_machine._SESSION_STORE == {}


def test_apply_seeded_sessions_pins_every_seeded_record() -> None:
    # Without pinning, every seeded session shares the same boot-time
    # `updated_at` and evicts together at 24h of uptime — the dashboard
    # read path doesn't refresh the clock. Pinning each record at seed
    # time is what makes the TTL guard in `_evict_expired` actually skip
    # them.
    demo_seed.apply_seeded_sessions()
    assert state_machine._SESSION_STORE
    assert all(r.pinned for r in state_machine._SESSION_STORE.values())


def test_apply_seeded_sessions_raises_on_unknown_customer_id(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    # Fixture-integrity check: a typo'd customer_id would otherwise plant
    # a dangling state-machine session that 404s on /customer/{id}.
    bad_fixture = tmp_path / "seed_sessions.json"
    bad_fixture.write_text(
        '[{"customer_id": "cust-bogus", "user_id": "user-qa", "actions": []}]',
        encoding="utf-8",
    )
    monkeypatch.setattr(demo_seed, "_SEED_PATH", bad_fixture)

    with pytest.raises(ValueError, match="cust-bogus"):
        demo_seed.apply_seeded_sessions()
