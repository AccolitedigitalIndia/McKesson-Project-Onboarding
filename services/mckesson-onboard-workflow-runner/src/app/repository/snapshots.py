"""Loads the pinned snapshot of an onboarding's workflow version.

A published snapshot never changes, so a parsed snapshot is cached by its hash: the hash is read
each time (one small query, and it is compared with the stored snapshot), the JSON and the parse
only when that hash has not been seen. The cache holds a few entries (one per published version in
use).

This is not a second copy of what ``config_client`` keeps: that one holds the raw JSON answer of the
service, this one the PARSED model built from it (``parse_snapshot`` validates and indexes the
whole definition, too much to repeat on every evaluation). Both are keyed by an immutable snapshot,
so neither can go stale.
"""

from __future__ import annotations

import uuid

from workflow_engine.snapshot import Snapshot, parse_snapshot

from app.repository.view import ViewRepository

_CACHE: dict[str, Snapshot] = {}
MAX_CACHED = 32


class SnapshotUnavailable(LookupError):
    """The onboarding's version has no snapshot, or the stored one does not match its hash."""


async def load_snapshot(repo: ViewRepository, case_uid: uuid.UUID) -> Snapshot:
    pinned = await repo.snapshot_hash(case_uid)
    if pinned is None:
        raise SnapshotUnavailable("the onboarding's workflow version has no snapshot")
    digest, matches = pinned
    if not matches:
        raise SnapshotUnavailable("the stored snapshot does not match its hash")
    cached = _CACHE.get(digest)
    if cached is None:
        cached = parse_snapshot(await repo.snapshot_json(case_uid))
        if len(_CACHE) >= MAX_CACHED:
            _CACHE.clear()
        _CACHE[digest] = cached
    return cached
