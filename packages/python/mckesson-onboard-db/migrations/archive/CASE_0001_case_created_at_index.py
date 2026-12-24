"""Database migration (Alembic), not a test: adds an index on the age of the onboarding cases.

The workflow runner's scan for cases with no start event (``onboarding_cases_without_start_event``,
every 15 minutes) filters on ``created_at`` and sorts by ``(created_at, uid)``. Without an index it
sorts the whole table on each pass. The index serves the filter and the order, so the scan reads
only as many rows as it needs.

It also joins the two heads (MERGE_0001: this PR, AUDIT_0001: dev).
Safe to repeat (``IF NOT EXISTS``). The downgrade drops the index.

Revision ID: CASE_0001
Revises: MERGE_0001, AUDIT_0001
Create Date: 2026-12-22
"""

from __future__ import annotations

from alembic import op

revision = "CASE_0001"
down_revision = ("MERGE_0001", "AUDIT_0001")
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        "CREATE INDEX IF NOT EXISTS onboarding_case_created_at_idx "
        "ON runtime.onboarding_case (created_at, uid)"
    )


def downgrade() -> None:
    op.execute("DROP INDEX IF EXISTS runtime.onboarding_case_created_at_idx")
