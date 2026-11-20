"""onboard.user: add the 'invited' status, and a placeholder external tenant

* ``user.status`` may now also be ``invited``: the invitation email has been sent, the person
  has not finished creating their account. (``active`` follows once they do; ``disabled`` as before.)
* ``UNASSIGNED`` is an external tenant with a fixed uid. Invited users are parked on it until
  they are assigned to their real customer tenant.

Revision ID: 0004
Revises: 0003
"""

from alembic import op

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None

_UNASSIGNED_TENANT_UID = "00000000-0000-0000-0000-000000000002"


def upgrade() -> None:
    op.execute('ALTER TABLE onboard."user" DROP CONSTRAINT user_status_ck')
    op.execute(
        'ALTER TABLE onboard."user" ADD CONSTRAINT user_status_ck '
        "CHECK (status IN ('invited', 'active', 'disabled'))"
    )
    op.execute(
        "INSERT INTO onboard.tenant (uid, tenant_code, tenant_type, name) "
        f"VALUES ('{_UNASSIGNED_TENANT_UID}', 'UNASSIGNED', 'external', 'Unassigned (invited users)')"
    )


def downgrade() -> None:
    # Rows that cannot satisfy the narrower constraint have to go first.
    op.execute("DELETE FROM onboard.user_addon_info WHERE user_uid IN "
               "(SELECT uid FROM onboard.\"user\" WHERE status = 'invited')")
    op.execute("DELETE FROM onboard.\"user\" WHERE status = 'invited'")
    op.execute(f"DELETE FROM onboard.tenant WHERE uid = '{_UNASSIGNED_TENANT_UID}'")
    op.execute('ALTER TABLE onboard."user" DROP CONSTRAINT user_status_ck')
    op.execute(
        'ALTER TABLE onboard."user" ADD CONSTRAINT user_status_ck '
        "CHECK (status IN ('active', 'disabled'))"
    )
