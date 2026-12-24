"""Database migration (Alembic), not a test: adds the permission that approves and rejects rules.

``onboard-rules`` lets one person write a rule (``rules.edit``, from migration 0008) and a different
person approve or reject it (``rules.review``). Nothing created ``rules.review``, so no role could
ever hold it. This creates the permission (``ON CONFLICT DO NOTHING``: running it twice changes
nothing).

It maps the permission to NO role. ROLE_0001 took every role-permission mapping away until the
permission matrix is signed off, and ``rules.edit`` is unmapped too, so mapping this one here would
decide something the matrix has not. Until the matrix maps ``rules.edit`` and ``rules.review``,
``onboard-rules`` answers 403 to everyone (a person who holds no role gets no session either). The
author and the reviewer being different people is enforced by uid in the service and by the
database, whatever roles the matrix gives.

The downgrade deletes the permission only while no role holds it (a mapping someone added since is
not silently lost: the downgrade stops and says so).

Revision ID: RULE_0001
Revises: WFE_0008
"""

import sqlalchemy as sa
from alembic import op

revision = "RULE_0001"
down_revision = "WFE_0008"
branch_labels = None
depends_on = None

_CODE = "rules.review"
_DESCRIPTION = "Approve or reject onboarding rules written by someone else"


def upgrade() -> None:
    op.get_bind().execute(
        sa.text(
            "INSERT INTO onboard.auth_permission (code, description) VALUES (:c, :d) "
            "ON CONFLICT (code) DO NOTHING"
        ),
        {"c": _CODE, "d": _DESCRIPTION},
    )


def downgrade() -> None:
    bind = op.get_bind()
    held = bind.execute(
        sa.text(
            "SELECT count(*) FROM onboard.auth_group_permission gp "
            "JOIN onboard.auth_permission p ON p.uid = gp.permission_uid WHERE p.code = :c"
        ),
        {"c": _CODE},
    ).scalar_one()
    if held:
        raise RuntimeError(
            f"Cannot downgrade RULE_0001: {held} role(s) hold {_CODE}. Remove those mappings first."
        )
    bind.execute(sa.text("DELETE FROM onboard.auth_permission WHERE code = :c"), {"c": _CODE})
