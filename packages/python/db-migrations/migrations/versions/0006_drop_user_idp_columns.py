"""Database migration (Alembic), not a test: applies this schema change to the real database.

onboard.user: drop ``idp_issuer`` and ``idp_user_id``

An external user's Okta id now lives on ``user_addon_info.okta_user_id`` (migration 0005), so the
identity-provider pair on the user table duplicated it. This drops the two columns together with
``user_idp_uk`` (unique pair) and ``user_idp_pair_ck`` (both or neither).

Before the drop, ids that were recorded only on the user row (people who signed in before the
invitation-service stored the Okta id) are copied to ``okta_user_id``. A value is skipped when it is
ambiguous (more than one user holds it) or already taken, so the copy can never break the unique
index.

The downgrade puts the empty columns and constraints back; the issuer and id values are not
restored (the issuer was never kept anywhere else).

Revision ID: 0006
Revises: 0005
"""

from alembic import op

revision = "0006"
down_revision = "0005"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        UPDATE onboard.user_addon_info a
           SET okta_user_id = u.idp_user_id
          FROM onboard."user" u
         WHERE a.user_uid = u.uid
           AND a.okta_user_id IS NULL
           AND u.idp_user_id IS NOT NULL
           AND NOT EXISTS (
                 SELECT 1 FROM onboard.user_addon_info b WHERE b.okta_user_id = u.idp_user_id)
           AND u.idp_user_id IN (
                 SELECT idp_user_id FROM onboard."user"
                  WHERE idp_user_id IS NOT NULL
                  GROUP BY idp_user_id HAVING count(*) = 1)
        """
    )
    op.execute('ALTER TABLE onboard."user" DROP CONSTRAINT user_idp_pair_ck')
    op.execute('ALTER TABLE onboard."user" DROP CONSTRAINT user_idp_uk')
    op.execute('ALTER TABLE onboard."user" DROP COLUMN idp_user_id')
    op.execute('ALTER TABLE onboard."user" DROP COLUMN idp_issuer')


def downgrade() -> None:
    op.execute('ALTER TABLE onboard."user" ADD COLUMN idp_issuer text')
    op.execute('ALTER TABLE onboard."user" ADD COLUMN idp_user_id text')
    op.execute(
        'ALTER TABLE onboard."user" ADD CONSTRAINT user_idp_uk UNIQUE (idp_issuer, idp_user_id)'
    )
    op.execute(
        'ALTER TABLE onboard."user" ADD CONSTRAINT user_idp_pair_ck '
        "CHECK ((idp_issuer IS NULL) = (idp_user_id IS NULL))"
    )
