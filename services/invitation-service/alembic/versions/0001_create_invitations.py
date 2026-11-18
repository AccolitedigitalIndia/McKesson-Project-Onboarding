"""create invitations

One row per invited email address. `status` starts as `staged` (the user was
created in Okta with activate=false) and moves to `active` once the Okta
activation call has succeeded and the invitation email was sent.

Constraint names follow app.db.base.NAMING_CONVENTION, wrapped in op.f()
because Alembic applies the naming convention to migration ops too.

Revision ID: 0001
Revises:
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "invitations",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column("email", sa.Text(), nullable=False),
        sa.Column("okta_user_id", sa.Text(), nullable=True),
        sa.Column("status", sa.Text(), server_default=sa.text("'staged'"), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column("activated_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint("status IN ('staged', 'active')", name=op.f("ck_invitations_status")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_invitations")),
        sa.UniqueConstraint("okta_user_id", name=op.f("uq_invitations_okta_user_id")),
    )
    op.create_index(
        "uq_invitations_email_lower", "invitations", [sa.text("lower(email)")], unique=True
    )


def downgrade() -> None:
    op.drop_index("uq_invitations_email_lower", table_name="invitations")
    op.drop_table("invitations")
