"""Join the two heads: SALES_0001 (dev) and WFR_0006 (the v2_5 release).

Revision ID: MERGE_0001
Revises: SALES_0001, WFR_0006
Create Date: 2026-12-22

The two branches changed different things (Sales release permissions; the v2_5 workflow release),
so nothing needs reconciling. This revision only gives the history one head again; it changes
no data.
"""

from __future__ import annotations

revision = "MERGE_0001"
down_revision = ("SALES_0001", "WFR_0006")
branch_labels = None
depends_on = None


def upgrade() -> None:
    pass


def downgrade() -> None:
    pass
