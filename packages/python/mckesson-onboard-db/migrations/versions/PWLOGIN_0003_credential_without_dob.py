# ruff: noqa: E501
"""Database migration (Alembic), not a test: applies this schema change to the real database.

onboard.user_credential: the first-time set-up no longer asks for a date of birth, only the two
security answers. The check constraint ``user_credential_password_or_setup_ck`` ("a user either has
a password or can still set one") no longer requires ``dob_hash``; it requires the two questions and
their answer hashes. The ``dob_hash`` column stays and may be NULL: rows made before this revision
keep their value and it is simply no longer read.

**Runs only in the ``dev`` and ``qa`` environments, and in ``local`` against a local database host** (loopback, or the Postgres Service of the local kind cluster), exactly like PWLOGIN_0001 (the table exists
nowhere else): for any other value of ``ENVIRONMENT``, including an unset one, ``upgrade()`` and
``downgrade()`` do nothing and say so in the log.

Every statement is ``ALTER TABLE IF EXISTS``: where the table was never made (a run with another
``ENVIRONMENT`` than the one the table was created under) there is nothing to change and nothing fails.

The downgrade puts the old constraint back as ``NOT VALID``: it is enforced for new and changed rows
but the rows made without a date of birth in the meantime are not checked, so the downgrade does not
fail on them.

Revision ID: PWLOGIN_0003
Revises: WFRUNNER_0001
"""

import logging
import os
from collections.abc import Mapping

from alembic import op

revision = "PWLOGIN_0003"
down_revision = "WFRUNNER_0001"
branch_labels = None
depends_on = None

# local: a developer's own database (same sign-in as dev and QA), and only when the connection goes to
# a local host: loopback, or the Postgres Service of the local kind cluster (infra/k8s/local).
ALLOWED_ENVIRONMENTS = ("local", "dev", "qa")
LOCAL_DATABASE_HOSTS = ("localhost", "127.0.0.1", "::1", "postgres.mckesson.svc.cluster.local")

_log = logging.getLogger("alembic.runtime.migration")

_CONSTRAINT = "user_credential_password_or_setup_ck"


def runs_here(environ: Mapping[str, str] | None = None, host: str | None = None) -> bool:
    """True for ``ENVIRONMENT`` = ``dev`` or ``qa``; for ``local`` only with a local database host.

    Case and spaces are ignored. ``host`` is the host of the database connection. It matters only
    for ``local``, and a missing host (a Unix socket, unknown) counts as not local.
    """
    env = os.environ if environ is None else environ
    name = (env.get("ENVIRONMENT") or "").strip().lower()
    if name == "local":
        return (host or "").strip().lower() in LOCAL_DATABASE_HOSTS
    return name in ALLOWED_ENVIRONMENTS


def _host_if_local() -> str | None:
    """The database host, read only for ``ENVIRONMENT=local`` (the one case that depends on it).

    Never logged or printed: a connection URL carries credentials.
    """
    if (os.environ.get("ENVIRONMENT") or "").strip().lower() != "local":
        return None
    bind = op.get_bind()
    if bind is None:
        return None
    url = bind.engine.url
    # ?host= / ?hostaddr= make the driver connect elsewhere than url.host says: not a local database
    if "host" in url.query or "hostaddr" in url.query:
        return None
    return url.host


def upgrade() -> None:
    if not runs_here(host=_host_if_local()):
        _log.warning("migration_skipped_environment_or_host: PWLOGIN_0003 upgrade does nothing here")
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
    if not runs_here(host=_host_if_local()):
        _log.warning("migration_skipped_environment_or_host: PWLOGIN_0003 downgrade does nothing here")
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
