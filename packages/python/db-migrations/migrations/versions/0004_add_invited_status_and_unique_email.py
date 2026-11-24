"""Database migration (Alembic), not a test: applies this schema change to the real database.

onboard.user: the 'invited' status, one external user per email, a placeholder tenant

* ``user.status`` may now also be ``invited``: the invitation email has been sent, the person has
  not finished creating their account. (``active`` follows once they do; ``disabled`` as before.)
  The ``user_status_ck`` CHECK constraint is dropped and not replaced, so the database no longer
  restricts the values; ``UserStatus`` in the application is the list of valid statuses.
* ``user_external_email_idx``: one external user per email, case-insensitively, so two concurrent
  invitations for one address cannot both create a row. The upgrade fails if duplicates already
  exist; merge or delete them first.
* ``UNASSIGNED`` is an external tenant with a fixed uid. Invited users are parked on it until
  they are assigned to their real customer tenant.

The downgrade refuses to run while any user is ``invited`` or still on the ``UNASSIGNED`` tenant:
undoing this migration would otherwise have to delete real people (and, by cascade, their Okta
details and permission grants).

Revision ID: 0004
Revises: 0003
"""

from alembic import op

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None

_UNASSIGNED = "00000000-0000-0000-0000-000000000002"


def upgrade() -> None:
    # The status list is no longer enforced by the database (no replacement CHECK): the
    # application's UserStatus enum is the source of truth for the allowed values.
    op.execute('ALTER TABLE onboard."user" DROP CONSTRAINT user_status_ck')
    op.execute(
        'CREATE UNIQUE INDEX user_external_email_idx ON onboard."user" (lower(email)) '
        "WHERE user_type = 'external'"
    )
    op.execute(
        "INSERT INTO onboard.tenant (uid, tenant_code, tenant_type, name) "
        f"VALUES ('{_UNASSIGNED}', 'UNASSIGNED', 'external', 'Unassigned (invited users)') "
        "ON CONFLICT DO NOTHING"
    )


def downgrade() -> None:
    op.execute(
        f"""
        DO $$
        BEGIN
          IF EXISTS (
            SELECT 1 FROM onboard."user"
            WHERE status = 'invited' OR tenant_uid = '{_UNASSIGNED}'
          ) THEN
            RAISE EXCEPTION
              'Cannot downgrade 0004: users are still invited or on the UNASSIGNED tenant. '
              'Move them to a real tenant (and resolve invited users) first.';
          END IF;
        END
        $$
        """
    )
    op.execute(f"DELETE FROM onboard.tenant WHERE uid = '{_UNASSIGNED}'")
    op.execute("DROP INDEX IF EXISTS onboard.user_external_email_idx")
    op.execute('ALTER TABLE onboard."user" DROP CONSTRAINT IF EXISTS user_status_ck')
    op.execute(
        'ALTER TABLE onboard."user" ADD CONSTRAINT user_status_ck '
        "CHECK (status IN ('active', 'disabled'))"
    )  # back to 0003: the original constraint (fails if a row has some other status)
