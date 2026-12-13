# ruff: noqa: E501
"""Database migration (Alembic), not a test: gives ``portal.admin`` its permissions in dev and QA, and
can create listed test users (the list ``TEST_USERS`` is empty on purpose).

**Runs only in the ``dev`` and ``qa`` environments**, exactly like PWLOGIN_0001 (anything else,
including an unset ``ENVIRONMENT``, does nothing and says so in the log).

**No person is created here and no personal secret is written in this file.** The date of birth and
the answers of a real person have few possible values, so even hashed they would let anyone with the
repository crack them offline and choose that person's password first. People are created from a
CSV file: the first administrator by an operator with ``python -m session_login.import_cli``, the
others on the admin page. ``provision`` and ``TEST_USERS`` stay for the tests; a unit test fails if
the list is not empty.

**It also gives ``portal.admin`` its permissions** (the dev/QA-only grant below). ``ROLE_0001`` removed
every role-permission mapping, and a staff user whose role holds nothing gets no session, so without
this an administrator could sign in and still land on the "role being set up" page. The list is a
frozen copy of ``portal.admin`` in the permission_matrix module of the models package (migrations never import
application code; a test keeps the two identical). Other roles are not touched. Production and every
other environment skip this like the rest of the revision, so nothing changes there.

``PWLOGIN_SEED=off`` skips the grant (and any listed people) (the table from PWLOGIN_0001 is unaffected). It
exists only for the test suites, which need an empty database; it can switch seeding off, never on,
so it has no use in a deployment.

Re-running is safe: an existing user, tenant, membership, role or credential is left as it is (a
password already chosen is never replaced). The downgrade removes the permission mappings it added, not users or passwords:
stay (delete a user to delete its credential, which cascades).

Revision ID: PWLOGIN_0002
Revises: PWLOGIN_0001
"""

import logging
import os
from collections.abc import Mapping, Sequence
from typing import Any

import sqlalchemy as sa
from alembic import op

revision = "PWLOGIN_0002"
down_revision = "PWLOGIN_0001"
branch_labels = None
depends_on = None

ALLOWED_ENVIRONMENTS = ("dev", "qa")

_log = logging.getLogger("alembic.runtime.migration")

# Entry fields (used by the tests): email, display_name, user_type ("internal" | "external"),
# tenant_code, tenant_name, role (staff), is_primary (contact), dob_hash, question_1,
# answer_1_hash, question_2, answer_2_hash.
TEST_USERS: tuple[Mapping[str, Any], ...] = ()
# Keep it empty. The proofs of a real person (date of birth, two answers) must not be committed, even
# hashed: they have few possible values, so anyone with the repository could crack them offline and
# choose the password first. People are created from a CSV file instead: the first administrator with
# `python -m session_login.import_cli` (an operator, with DATABASE_URL), the others through the
# admin page. A unit test fails if this list is not empty.


# Frozen copy of ROLES["portal.admin"] in the models package's permission_matrix (a unit test compares them).
PORTAL_ADMIN_PERMISSIONS: tuple[str, ...] = (
    "case.view_cross_team",
    "configurator.access",
    "envelope.void_approve",
    "invitation.resend",
    "queue.view_own",
    "queue.view_team",
    "roles.manage",
    "task.reassign",
    "validation.override",
)


def grant_portal_admin_permissions(bind: sa.engine.Connection) -> None:
    """Map ``portal.admin`` to its permissions (dev and QA only: the caller checks). Idempotent.
    Raises ValueError if the role or one of the permissions does not exist."""
    if (
        bind.execute(
            sa.text("SELECT 1 FROM onboard.auth_group WHERE group_name = 'portal.admin'")
        ).scalar()
        is None
    ):
        raise ValueError("the portal.admin role does not exist")
    bind.execute(
        sa.text(
            "INSERT INTO onboard.auth_group_permission (group_uid, permission_uid) "
            "SELECT g.uid, p.uid FROM onboard.auth_group g, onboard.auth_permission p "
            "WHERE g.group_name = 'portal.admin' AND p.code = ANY(:codes) "
            "ON CONFLICT (group_uid, permission_uid) DO NOTHING"
        ),
        {"codes": list(PORTAL_ADMIN_PERMISSIONS)},
    )
    held = bind.execute(
        sa.text(
            "SELECT count(*) FROM onboard.auth_group_permission gp "
            "JOIN onboard.auth_group g ON g.uid = gp.group_uid "
            "JOIN onboard.auth_permission p ON p.uid = gp.permission_uid "
            "WHERE g.group_name = 'portal.admin' AND p.code = ANY(:codes)"
        ),
        {"codes": list(PORTAL_ADMIN_PERMISSIONS)},
    ).scalar()
    if held != len(PORTAL_ADMIN_PERMISSIONS):
        raise ValueError("a portal.admin permission does not exist in auth_permission")


def revoke_portal_admin_permissions(bind: sa.engine.Connection) -> None:
    """Undo `grant_portal_admin_permissions`: remove exactly those mappings (and no others)."""
    bind.execute(
        sa.text(
            "DELETE FROM onboard.auth_group_permission gp USING onboard.auth_group g, "
            "onboard.auth_permission p WHERE gp.group_uid = g.uid AND gp.permission_uid = p.uid "
            "AND g.group_name = 'portal.admin' AND p.code = ANY(:codes)"
        ),
        {"codes": list(PORTAL_ADMIN_PERMISSIONS)},
    )


def runs_here(environ: Mapping[str, str] | None = None) -> bool:
    """True only for ``ENVIRONMENT`` = ``dev`` or ``qa`` (case and spaces ignored)."""
    env = os.environ if environ is None else environ
    return (env.get("ENVIRONMENT") or "").strip().lower() in ALLOWED_ENVIRONMENTS


_REQUIRED = ("email", "display_name", "user_type", "tenant_code", "dob_hash",
             "question_1", "answer_1_hash", "question_2", "answer_2_hash")  # fmt: skip


def check_entry(entry: Mapping[str, Any]) -> None:
    """Raises ValueError (with no personal data in the text) for an entry that cannot be applied."""
    missing = [k for k in _REQUIRED if not str(entry.get(k) or "").strip()]
    if missing:
        raise ValueError(f"a test user entry lacks: {', '.join(missing)}")
    kind = entry["user_type"]
    if kind not in ("internal", "external"):
        raise ValueError("user_type must be 'internal' or 'external'")
    if kind == "internal" and not entry.get("role"):
        raise ValueError("a staff test user needs a role")
    for key in ("dob_hash", "answer_1_hash", "answer_2_hash"):
        if not str(entry[key]).startswith("$argon2id$"):
            raise ValueError(f"{key} must be an argon2id hash")


def provision(bind: sa.engine.Connection, users: Sequence[Mapping[str, Any]]) -> None:
    """Apply the entries with the given connection (the migration and its test both call this)."""
    for entry in users:
        check_entry(entry)
        _provision_one(bind, entry)


def _provision_one(bind: sa.engine.Connection, e: Mapping[str, Any]) -> None:
    kind = e["user_type"]
    email = e["email"].strip()
    uid = bind.execute(
        sa.text('SELECT uid FROM onboard."user" WHERE user_type = :k AND lower(email) = lower(:e)'),
        {"k": kind, "e": email},
    ).scalar()
    if uid is not None:
        # Someone who already exists is left exactly as they are (as the CSV import does): a listed
        # entry must never add a tenant, a role or a claimable credential to an existing account.
        _log.warning("test_user_skipped: the user already exists")
        return
    if uid is None:
        uid = bind.execute(
            sa.text(
                'INSERT INTO onboard."user" (user_type, email, display_name, status) '
                "VALUES (:k, :e, :n, 'active') RETURNING uid"
            ),
            {"k": kind, "e": email, "n": e["display_name"]},
        ).scalar()

    tenant = bind.execute(
        sa.text("SELECT uid FROM onboard.tenant WHERE tenant_code = :c"), {"c": e["tenant_code"]}
    ).scalar()
    if tenant is None:
        if kind == "internal":
            raise ValueError("an internal test user needs an existing internal tenant code")
        tenant = bind.execute(
            sa.text(
                "INSERT INTO onboard.tenant (tenant_code, tenant_type, name) "
                "VALUES (:c, 'external', :n) RETURNING uid"
            ),
            {"c": e["tenant_code"], "n": e.get("tenant_name") or e["tenant_code"]},
        ).scalar()
    bind.execute(
        sa.text(
            "INSERT INTO onboard.user_tenant (user_uid, tenant_uid) VALUES (:u, :t) "
            "ON CONFLICT (user_uid, tenant_uid) DO NOTHING"
        ),
        {"u": uid, "t": tenant},
    )

    if kind == "internal":
        granted = bind.execute(
            sa.text(
                "INSERT INTO onboard.user_group (user_uid, group_uid, tenant_uid) "
                "SELECT :u, g.uid, :t FROM onboard.auth_group g WHERE g.group_name = :r "
                "ON CONFLICT (user_uid, group_uid, tenant_uid) DO NOTHING RETURNING uid"
            ),
            {"u": uid, "t": tenant, "r": e["role"]},
        ).scalar()
        known = bind.execute(
            sa.text("SELECT 1 FROM onboard.auth_group WHERE group_name = :r"), {"r": e["role"]}
        ).scalar()
        if granted is None and known is None:
            raise ValueError("a staff test user names a role that does not exist")
    else:
        bind.execute(
            sa.text(
                "INSERT INTO onboard.user_addon_info (user_uid, user_type, okta_login, is_primary) "
                "VALUES (:u, 'external', :e, :p) ON CONFLICT (user_uid) DO NOTHING"
            ),
            {"u": uid, "e": email, "p": bool(e.get("is_primary", False))},
        )

    bind.execute(
        sa.text(
            "INSERT INTO onboard.user_credential "
            "(user_uid, dob_hash, question_1, answer_1_hash, question_2, answer_2_hash) "
            "VALUES (:u, :d, :q1, :a1, :q2, :a2) ON CONFLICT (user_uid) DO NOTHING"
        ),
        {
            "u": uid,
            "d": e["dob_hash"],
            "q1": e["question_1"],
            "a1": e["answer_1_hash"],
            "q2": e["question_2"],
            "a2": e["answer_2_hash"],
        },
    )


def upgrade() -> None:
    if not runs_here():
        _log.warning("migration_skipped_not_dev_qa: PWLOGIN_0002 upgrade does nothing here")
        return
    if (os.environ.get("PWLOGIN_SEED") or "").strip().lower() == "off":
        _log.warning("test_users_skipped: PWLOGIN_SEED=off")
        return
    provision(op.get_bind(), TEST_USERS)
    grant_portal_admin_permissions(op.get_bind())
    _log.info("test_users_provisioned: count=%d", len(TEST_USERS))


def downgrade() -> None:
    # The permission mappings this revision added are removed; people (and a password someone chose)
    # are not: removing them is not a schema change, delete the users by hand if needed.
    if not runs_here():
        _log.warning("migration_skipped_not_dev_qa: PWLOGIN_0002 downgrade does nothing here")
        return
    revoke_portal_admin_permissions(op.get_bind())
