"""In-memory customer store.

Seeds from `customers.json` on first access — fixtures are "what the
database knew" at startup. Runtime activity (engine output, broker
writes) updates the in-memory representation; reads through this store
return the current state, not the raw fixture.

Only mutator wired today is `upsert_verifications`, called by B1.5's
engine consumer (`GET /validation`). Future hooks (broker results,
draft→customer merge on /submit) plug into the same store.

Counterpart to `app.workflow.state_machine._SESSION_STORE`: this store
holds the *customer record* (business info, archetype, verifications) —
globally readable, no per-user ownership; the M1 reviewer dashboard
sees every customer regardless of which rep is onboarding them. The
session store holds the *per-user wizard draft* (current step,
in-progress field values, upload IDs, classifier confidence) and is
ownership-checked against `user_id`. Both are keyed by customer_id but
model different things: customer = "what's true on file," session =
"where in the workflow." The PoC doesn't create customers via /save —
every wizard session is keyed against an existing fixture customer; the
lead → customer creation step is H1 scope.

PoC-only: no TTL, no eviction, no persistence. Process restart re-seeds
from fixtures. H1 swaps for a real datastore.

Single-worker assumption: `_ensure_seeded` does a check-then-act on
`_SEEDED` without a lock. Under multi-worker (`uvicorn --workers N`)
each worker has its own copy of `_STORE` regardless, so concurrency
doesn't introduce corruption — concurrent first-access threads in one
worker may both seed (idempotent: same data twice). The PoC runs
single-worker; H1 must lift this to a shared store before any
horizontal-scaling step. Mirrors the same gate in
`app/debug_controls.py`.
"""

from __future__ import annotations

from collections.abc import Iterable

from app.data.fixtures import load_customers
from shared_api.schemas import CustomerProfile, RegulatoryVerificationRecord

# Module-level dict keyed by customer_id. Lazy-seeded on first access so
# fixture loading defers to first request rather than import time.
_STORE: dict[str, CustomerProfile] = {}
_SEEDED = False


def _ensure_seeded() -> None:
    global _SEEDED
    if _SEEDED:
        return
    for customer in load_customers():
        _STORE[customer.id] = customer.model_copy(deep=True)
    _SEEDED = True


def get(customer_id: str) -> CustomerProfile | None:
    """Return the current customer record, or None if unknown.

    Deep-copied so callers can't mutate store state through the
    returned reference. Routes that need to 404 should map None.
    """
    _ensure_seeded()
    record = _STORE.get(customer_id)
    return None if record is None else record.model_copy(deep=True)


def list_all() -> list[CustomerProfile]:
    """Return all customers as deep copies, in fixture-load order."""
    _ensure_seeded()
    return [c.model_copy(deep=True) for c in _STORE.values()]


def upsert_verifications(
    customer_id: str, records: Iterable[RegulatoryVerificationRecord]
) -> list[RegulatoryVerificationRecord]:
    """Apply `records` to `customer_id`'s `verifications` list.

    Each incoming record overwrites any existing entry with the same
    `type` (the regulator vocabulary maps 1:1 to VerificationTypeEnum,
    so engine output replaces a prior fixture entry rather than
    duplicating it). Existing entries for types not in `records` are
    preserved in place; new types are appended in input order.

    Raises KeyError on unknown customer_id — callers should look up the
    customer first and return 404 before calling this.

    Returns the customer's merged verifications list (deep-copied).
    """
    _ensure_seeded()
    record = _STORE.get(customer_id)
    if record is None:
        raise KeyError(f"No customer '{customer_id}'")
    index_by_type = {v.type: i for i, v in enumerate(record.verifications)}
    merged = list(record.verifications)
    for incoming in records:
        idx = index_by_type.get(incoming.type)
        if idx is None:
            index_by_type[incoming.type] = len(merged)
            merged.append(incoming)
        else:
            merged[idx] = incoming
    record.verifications = merged
    return [v.model_copy(deep=True) for v in merged]


def reset() -> None:
    """Test helper — drops all state and forces re-seed on next access."""
    global _SEEDED
    _STORE.clear()
    _SEEDED = False
