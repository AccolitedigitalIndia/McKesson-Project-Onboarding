"""Database migration (Alembic), not a test: retires the test sign-in credentials that earlier
revisions seeded (``PWLOGIN_0002``, ``PWLOGIN_0004``, ``ASSIGN_0001``). ADR-0009, addendum.

**Runs only in the ``dev`` and ``qa`` environments.** ``local`` keeps the seeded credentials (a
developer's own database), and production never had them. ``PWLOGIN_SEED`` does not affect it:
this is not seeding, and it must act on a database that was seeded earlier.

Rows are chosen by the committed values themselves, read from the earlier revision files, so only
an unchanged seeded value matches:

* a credential whose password is still the seeded one is deleted, with that user's password
  sign-in sessions;
* a credential with no password that still holds the seeded set-up values is deleted;
* a credential with a chosen password that still holds the seeded set-up values keeps the password
  and loses those values, so a later password reset cannot bring them back into use.

Users, tenants, roles and permissions stay. With no credential row an account can neither sign in
nor go through the first-time set-up. New credentials come from the CSV import (ADR-0009).

The downgrade restores nothing.

Revision ID: 241226_3_CLEANUP_01
Revises: VIEW_0001
"""

import importlib.util
import logging
import os
from collections.abc import Mapping
from pathlib import Path
from types import ModuleType

import sqlalchemy as sa
from alembic import op

revision = "241226_3_CLEANUP_01"
down_revision = "VIEW_0001"
branch_labels = None
depends_on = None

ALLOWED_ENVIRONMENTS = ("dev", "qa")

_log = logging.getLogger("alembic.runtime.migration")

_DELETE_SEEDED_PASSWORDS = sa.text(
    "DELETE FROM onboard.user_credential WHERE password_hash = :h RETURNING user_uid"
)
_END_SESSIONS = sa.text(
    "DELETE FROM onboard.user_session WHERE user_uid = ANY(:uids) AND idp_issuer = 'password-login'"
)
_DELETE_UNCLAIMED = sa.text(
    "DELETE FROM onboard.user_credential "
    "WHERE password_hash IS NULL AND answer_1_hash = :a1 AND answer_2_hash = :a2"
)
_CLEAR_CLAIMED = sa.text(
    "UPDATE onboard.user_credential SET dob_hash = NULL, question_1 = NULL, answer_1_hash = NULL, "
    "question_2 = NULL, answer_2_hash = NULL "
    "WHERE password_hash IS NOT NULL AND answer_1_hash = :a1 AND answer_2_hash = :a2"
)


def runs_here(environ: Mapping[str, str] | None = None) -> bool:
    """True only for ``ENVIRONMENT`` = ``dev`` or ``qa`` (case and spaces are ignored)."""
    env = os.environ if environ is None else environ
    return (env.get("ENVIRONMENT") or "").strip().lower() in ALLOWED_ENVIRONMENTS


def _earlier(file_name: str) -> ModuleType:
    """An earlier revision loaded by path, for the values it seeded."""
    path = Path(__file__).with_name(file_name)
    spec = importlib.util.spec_from_file_location(f"seeded_{path.stem.lower()}", path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"{file_name} cannot be loaded")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def retire(bind: sa.engine.Connection) -> None:
    """Retire the seeded credentials with the given connection (the migration and its test both
    call this). Idempotent."""
    if bind.execute(sa.text("SELECT to_regclass('onboard.user_credential')")).scalar() is None:
        _log.warning("seeded_credentials_retire_skipped: no user_credential table")
        return

    password_hash = _earlier("PWLOGIN_0004_role_test_users.py").PASSWORD_HASH
    uids = list(bind.execute(_DELETE_SEEDED_PASSWORDS, {"h": password_hash}).scalars())
    sessions = bind.execute(_END_SESSIONS, {"uids": uids}).rowcount if uids else 0

    unclaimed = cleared = 0
    for entry in _earlier("PWLOGIN_0002_users.py").USERS:
        values = {"a1": entry["answer_1_hash"], "a2": entry["answer_2_hash"]}
        unclaimed += bind.execute(_DELETE_UNCLAIMED, values).rowcount
        cleared += bind.execute(_CLEAR_CLAIMED, values).rowcount

    _log.info(
        "seeded_credentials_retired: passwords=%d sessions=%d unclaimed=%d setup_values=%d",
        len(uids),
        sessions,
        unclaimed,
        cleared,
    )


def upgrade() -> None:
    if not runs_here():
        _log.warning(
            "migration_skipped_environment_or_host: 241226_3_CLEANUP_01 upgrade does nothing here"
        )
        return
    retire(op.get_bind())


def downgrade() -> None:
    _log.warning("seeded_credentials_not_restored: 241226_3_CLEANUP_01 downgrade does nothing")
