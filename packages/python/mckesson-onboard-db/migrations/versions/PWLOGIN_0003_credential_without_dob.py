# ruff: noqa: E501
"""Database migration (Alembic), not a test: applies this schema change to the real database.

onboard.user_credential: the first-time set-up no longer asks for a date of birth, only the two
security answers. The check constraint ``user_credential_password_or_setup_ck`` ("a user either has
a password or can still set one") no longer requires ``dob_hash``; it requires the two questions and
their answer hashes. The ``dob_hash`` column stays and may be NULL: rows made before this revision
keep their value and it is simply no longer read.

**Runs only in the ``dev`` and ``qa`` environments**, exactly like PWLOGIN_0001 (the table exists
nowhere else): for any other value of ``ENVIRONMENT``, including an unset one, ``upgrade()`` and
``downgrade()`` do nothing and say so in the log.

Every statement is ``ALTER TABLE IF EXISTS``: where the table was never made (a run with another
``ENVIRONMENT`` than the one the table was created under) there is nothing to change and nothing fails.

The downgrade puts the old constraint back as ``NOT VALID``: it is enforced for new and changed rows
but the rows made without a date of birth in the meantime are not checked, so the downgrade does not
fail on them.

Revision ID: PWLOGIN_0003
Revises: ROLE_0004
"""

import logging
import os
from collections.abc import Mapping

from alembic import op

revision = "PWLOGIN_0003"
down_revision = "ROLE_0004"
branch_labels = None
depends_on = None

ALLOWED_ENVIRONMENTS = ("local", "dev", "qa")  # local: a developer's own database (same sign-in as dev and QA)

_log = logging.getLogger("alembic.runtime.migration")

_CONSTRAINT = "user_credential_password_or_setup_ck"


def runs_here(environ: Mapping[str, str] | None = None) -> bool:
    env = os.environ if environ is None else environ
    return (env.get("ENVIRONMENT") or "").strip().lower() in ALLOWED_ENVIRONMENTS


def upgrade() -> None:
    if not runs_here():
        _log.warning("migration_skipped_not_dev_qa: PWLOGIN_0003 upgrade does nothing here")
        return
    op.execute(
        f"ALTER TABLE IF EXISTS onboard.user_credential DROP CONSTRAINT IF EXISTS {_CONSTRAINT}"
    )
    op.execute(
        f"""
        ALTER TABLE IF EXISTS onboard.user_credential ADD CONSTRAINT {_CONSTRAINT} CHECK (
          password_hash IS NOT NULL OR (
            question_1 IS NOT NULL AND answer_1_hash IS NOT NULL
            AND question_2 IS NOT NULL AND answer_2_hash IS NOT NULL))
        """
    )


def downgrade() -> None:
    if not runs_here():
        _log.warning("migration_skipped_not_dev_qa: PWLOGIN_0003 downgrade does nothing here")
        return
    op.execute(
        f"ALTER TABLE IF EXISTS onboard.user_credential DROP CONSTRAINT IF EXISTS {_CONSTRAINT}"
    )
    op.execute(
        f"""
        ALTER TABLE IF EXISTS onboard.user_credential ADD CONSTRAINT {_CONSTRAINT} CHECK (
          password_hash IS NOT NULL OR (
            dob_hash IS NOT NULL AND question_1 IS NOT NULL AND answer_1_hash IS NOT NULL
            AND question_2 IS NOT NULL AND answer_2_hash IS NOT NULL)) NOT VALID
        """
    )
