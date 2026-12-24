# ruff: noqa: E501
"""Database migration (Alembic), not a test: gives ``portal.admin`` its permissions in dev and QA, and
creates the listed users (``USERS``: the first administrator).

**Runs only in the ``dev`` and ``qa`` environments, and in ``local`` against a local database host** (loopback, or the Postgres Service of the local kind cluster), exactly like PWLOGIN_0001 (anything else,
including an unset ``ENVIRONMENT``, does nothing and says so in the log).

**The people listed in ``USERS`` are created here**, each with a ``user_credential`` row **without a
password**: the person chooses it the first time they open ``/login/ba`` by giving their date of birth
and the answers to their two security questions. No personal secret is written in this file:
``dob_hash``, ``answer_1_hash`` and ``answer_2_hash`` are argon2id hashes made by
``python -m session_login.provision_hash``. Known and accepted risk (dev and QA only):
a date of birth and two short answers have few possible values, so someone who can read the
repository could crack the hashes offline and choose that person's password first. Use test
accounts, never real people's secrets. Further people come from a CSV file
(``python -m session_login.import_cli``, or the admin page) or from a new revision.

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

# local: a developer's own database (same sign-in as dev and QA), and only when the connection goes to
# a local host: loopback, or the Postgres Service of the local kind cluster (infra/k8s/local).
ALLOWED_ENVIRONMENTS = ("local", "dev", "qa")
LOCAL_DATABASE_HOSTS = ("localhost", "127.0.0.1", "::1", "postgres.mckesson.svc.cluster.local")

_log = logging.getLogger("alembic.runtime.migration")

# Entry fields (used by the tests): email, display_name, user_type ("internal" | "external"),
# tenant_code, tenant_name, role (staff), is_primary (contact), dob_hash, question_1,
# answer_1_hash, question_2, answer_2_hash.
USERS: tuple[Mapping[str, Any], ...] = (
    {
        "email": "sree_admin@mck.com",
        "display_name": "Sree Admin",
        "user_type": "internal",
        "tenant_code": "MCKESSON",
        "dob_hash": "$argon2id$v=19$m=65536,t=3,p=4$5VqJ+Rz/k6fHdXvKBDZXNQ$nAQlqBxwUb/pan6UqOpFkpgGH5ojLTtdEjeDSODwh+Y",
        "question_1": "Color?",
        "answer_1_hash": "$argon2id$v=19$m=65536,t=3,p=4$hpmO9XLMeTxYFa00a9WiVQ$3cbTFInAP8iziWRoSNkLMBU/o7qF+LxxU1topWXUT1o",
        "question_2": "Bird ?",
        "answer_2_hash": "$argon2id$v=19$m=65536,t=3,p=4$Mkmqq8ZvvpJoEJHvT4/x3Q$FgUNPqZdREtByPXujI2cEVbPHXC++6dphM0t4yqsFNA",
        "role": "portal.admin",
    },
)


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


_REQUIRED = ("email", "display_name", "user_type", "tenant_code", "dob_hash",
             "question_1", "answer_1_hash", "question_2", "answer_2_hash")  # fmt: skip


def check_entry(entry: Mapping[str, Any]) -> None:
    """Raises ValueError (with no personal data in the text) for an entry that cannot be applied."""
    missing = [k for k in _REQUIRED if not str(entry.get(k) or "").strip()]
    if missing:
        raise ValueError(f"a user entry lacks: {', '.join(missing)}")
    kind = entry["user_type"]
    if kind not in ("internal", "external"):
        raise ValueError("user_type must be 'internal' or 'external'")
    if kind == "internal" and not entry.get("role"):
        raise ValueError("a staff user needs a role")
    for key in ("dob_hash", "answer_1_hash", "answer_2_hash"):
        if not str(entry[key]).startswith("$argon2id$"):
            raise ValueError(f"{key} must be an argon2id hash (use session_login.provision_hash)")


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
            raise ValueError("an internal user needs an existing internal tenant code")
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
            raise ValueError("a staff user names a role that does not exist")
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
    if not runs_here(host=_host_if_local()):
        _log.warning("migration_skipped_environment_or_host: PWLOGIN_0002 upgrade does nothing here")
        return
    if (os.environ.get("PWLOGIN_SEED") or "").strip().lower() == "off":
        _log.warning("users_skipped: PWLOGIN_SEED=off")
        return
    provision(op.get_bind(), USERS)
    grant_portal_admin_permissions(op.get_bind())
    _log.info("users_provisioned: count=%d", len(USERS))


def downgrade() -> None:
    # The permission mappings this revision added are removed; people (and a password someone chose)
    # are not: removing them is not a schema change, delete the users by hand if needed.
    if not runs_here(host=_host_if_local()):
        _log.warning("migration_skipped_environment_or_host: PWLOGIN_0002 downgrade does nothing here")
        return
    revoke_portal_admin_permissions(op.get_bind())
