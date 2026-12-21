# ruff: noqa: E501
"""Database migration (Alembic), not a test: applies this schema change to the real database.

onboard.user_credential: the password of a user who signs in with an email and a password, and the
details that let the user set that password the first time (date of birth and two security
questions with their answers).

**Runs only in the ``dev`` and ``qa`` environments, and in ``local`` against a local database host** (loopback, or the Postgres Service of the local kind cluster; a ``local`` run against any other host does nothing). The revision is part of the one migration
history everywhere (a second head would break ``alembic upgrade head`` and ``alembic check``), but
``upgrade()`` and ``downgrade()`` do their work only when the ``ENVIRONMENT`` variable is ``dev`` or
``qa`` (or ``local`` with a local database host). For any other value, including an unset ``ENVIRONMENT`` (which counts as production
everywhere in this repo), they do nothing and say so in the log: production records the revision
as applied and the table is never created there.

The migrate Job must therefore pass ``ENVIRONMENT`` (the chart renders it from
``global.environment``). A missing value skips the revision, which is the safe direction.

One row per user; deleting the user deletes the credential. Only argon2id hashes are stored: of the
password, of the date of birth and of the two answers. A row with no ``password_hash`` is a user
who has not chosen a password yet (PWLOGIN_0002 creates such rows); the first-time set-up needs the
date of birth and both answers and has its own attempt counter and lockout.

Revision ID: PWLOGIN_0001
Revises: RULE_0001
"""

import logging
import os
from collections.abc import Mapping

from alembic import op

revision = "PWLOGIN_0001"
down_revision = "RULE_0001"
branch_labels = None
depends_on = None

# The only environments this revision acts in. Everything else, unset included, is a no-op.
# local: a developer's own database (same sign-in as dev and QA), and only when the connection goes to
# a local host: loopback, or the Postgres Service of the local kind cluster (infra/k8s/local).
ALLOWED_ENVIRONMENTS = ("local", "dev", "qa")
LOCAL_DATABASE_HOSTS = ("localhost", "127.0.0.1", "::1", "postgres.mckesson.svc.cluster.local")

# Alembic's own logger: a migration has no application logging setup (ADR-0005 covers services).
_log = logging.getLogger("alembic.runtime.migration")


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


_UPGRADE = [
    """
CREATE TABLE onboard.user_credential (
  uid                 uuid NOT NULL DEFAULT gen_random_uuid(),
  user_uid            uuid NOT NULL,
  password_hash       text,
  dob_hash            text,
  question_1          text,
  answer_1_hash       text,
  question_2          text,
  answer_2_hash       text,
  setup_failed_attempts integer NOT NULL DEFAULT 0,
  setup_locked_until  timestamptz,
  setup_last_failed_at timestamptz,
  password_changed_at timestamptz NOT NULL DEFAULT now(),
  failed_attempts     integer NOT NULL DEFAULT 0,
  locked_until        timestamptz,
  last_failed_at      timestamptz,
  created_at          timestamptz NOT NULL DEFAULT now(),
  updated_at          timestamptz NOT NULL DEFAULT now(),
  created_by          uuid,
  updated_by          uuid,
  retention_days      integer,
  CONSTRAINT user_credential_pk                PRIMARY KEY (uid),
  CONSTRAINT user_credential_user_uid_uk       UNIQUE (user_uid),
  CONSTRAINT user_credential_failed_attempts_ck CHECK (failed_attempts >= 0),
  CONSTRAINT user_credential_setup_failed_attempts_ck CHECK (setup_failed_attempts >= 0),
  -- a user either has a password or can still set one (every first-time detail is present)
  CONSTRAINT user_credential_password_or_setup_ck CHECK (
    password_hash IS NOT NULL OR (
      dob_hash IS NOT NULL AND question_1 IS NOT NULL AND answer_1_hash IS NOT NULL
      AND question_2 IS NOT NULL AND answer_2_hash IS NOT NULL)),
  CONSTRAINT user_credential_retention_days_ck CHECK (retention_days IS NULL OR retention_days > 0),
  -- deleting a user deletes their password
  CONSTRAINT user_credential_user_uid_fk       FOREIGN KEY (user_uid)
    REFERENCES onboard."user" (uid) ON DELETE CASCADE,
  CONSTRAINT user_credential_created_by_fk     FOREIGN KEY (created_by) REFERENCES onboard."user" (uid),
  CONSTRAINT user_credential_updated_by_fk     FOREIGN KEY (updated_by) REFERENCES onboard."user" (uid)
)
""",
    "CREATE TRIGGER user_credential_set_updated_at BEFORE UPDATE ON onboard.user_credential "
    "FOR EACH ROW EXECUTE FUNCTION onboard.set_updated_at()",
]


def upgrade() -> None:
    if not runs_here(host=_host_if_local()):
        _log.warning("migration_skipped_environment_or_host: PWLOGIN_0001 upgrade does nothing here")
        return
    for statement in _UPGRADE:
        op.execute(statement)


def downgrade() -> None:
    if not runs_here(host=_host_if_local()):
        _log.warning("migration_skipped_environment_or_host: PWLOGIN_0001 downgrade does nothing here")
        return
    op.execute("DROP TABLE IF EXISTS onboard.user_credential")  # takes its trigger with it
