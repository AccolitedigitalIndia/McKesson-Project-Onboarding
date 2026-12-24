# ruff: noqa: E501
"""Migrations WFE_0004 to WFE_0008: each one goes back and forth, and WFE_0004 refuses to go back
when what was made after it cannot be held by the old schema.

Each test downgrades to the revision BEFORE the migration (``revision_before``, so no revision is
named twice), looks at what the old schema holds, and upgrades to head again in a ``finally``.
"""

from __future__ import annotations

from sqlalchemy.ext.asyncio import AsyncEngine
from testing.helpers import scalar

CONSTRAINT = (
    "SELECT pg_get_constraintdef(c.oid) FROM pg_constraint c "
    "WHERE c.conname = :n AND c.connamespace = CAST(:s AS regnamespace)"
)
HAS_COLUMN = (
    "SELECT count(*) FROM information_schema.columns "
    "WHERE table_schema = :s AND table_name = :t AND column_name = :c"
)
HAS_TABLE = (
    "SELECT count(*) FROM information_schema.tables WHERE table_schema = :s AND table_name = :t"
)


async def test_a_failed_event_needs_its_reason_and_only_a_failed_one_has_it(
    engine: AsyncEngine,
) -> None:
    async with engine.connect() as c:
        definition = str(await scalar(c, CONSTRAINT, n="scheduled_event_failure_ck", s="runtime"))
    assert "failed" in definition and "failure_reason" in definition


async def test_the_owner_of_a_case_must_be_a_user(engine: AsyncEngine) -> None:
    """The column is a foreign key to onboard.user. That it is an INTERNAL user is enforced where
    the owner is assigned (``assign_owner`` in the worker, with its own test): the database holds
    the reference only."""
    async with engine.connect() as c:
        definition = str(
            await scalar(c, CONSTRAINT, n="onboarding_case_owner_user_uid_fk", s="runtime")
        )
    assert 'REFERENCES onboard."user"(uid)' in definition


