"""Database migration (Alembic), not a test: changes the real database structure.

Adds ``onboard.user_session.view_role``: the staff role whose dashboard the person is working in.

A staff member may hold several roles. The role used to travel in the dashboard address and in the
queue request; now the server remembers it with the session, so neither carries it. ``NULL`` means
"no choice made": the person's highest-priority role applies. The value is only ever a selector
among roles the person holds (checked on every call against ``user_group``); it grants nothing.
The column is named ``view_role`` because ``current_role`` is a reserved word in PostgreSQL.

Idempotent (``IF EXISTS`` / ``IF NOT EXISTS``). The downgrade drops the column.

Revision ID: VIEW_0001
Revises: DEDUPE_0001
"""

from alembic import op

revision = "VIEW_0001"
down_revision = "DEDUPE_0001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("ALTER TABLE onboard.user_session ADD COLUMN IF NOT EXISTS view_role text")


def downgrade() -> None:
    op.execute("ALTER TABLE onboard.user_session DROP COLUMN IF EXISTS view_role")
