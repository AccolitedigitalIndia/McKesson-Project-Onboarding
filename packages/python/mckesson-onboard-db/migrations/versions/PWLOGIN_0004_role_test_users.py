# ruff: noqa: E501
"""Database migration (Alembic), not a test: creates one email + password test user for each staff
role, all with the same password (only its argon2id hash is written here).

**Runs only in the ``dev`` and ``qa`` environments, and in ``local`` against a local database host** (loopback, or the Postgres Service of the local kind cluster), exactly like PWLOGIN_0001/0002 (anything else,
including an unset ``ENVIRONMENT``, does nothing and says so in the log). ``PWLOGIN_SEED=off`` skips it
(for the test suites, which need an empty database; it can switch seeding off, never on).

The users are ``mckesson_<team>_<role>@mck.com`` (``spec`` = specialist, ``tl`` = team lead), one per
staff role: the five departments' specialist and team lead, the onboarding specialist and team lead,
``bd.sales_ae`` and ``portal.admin``. All of them go in McKesson (``MCKESSON``), the super tenant,
like ``sree_admin``. The two customer roles (``primary``, ``secondary``) are
left out until their personas are ready.

Each user is created ``active`` with a ``user_credential`` that already has its ``password_hash``, so
the person signs in at ``/login/ba`` with the email and the password straight away (no first-time
questions). Known and accepted risk (dev and QA only): the password is a common one, so anyone who can
read the repository can recover it from the hash. These are test accounts, never real people.

Roles get no permissions here: what a role may do is whatever the database maps to it. A role that
holds nothing gets no session (``ROLE_0001``/``ROLE_0002``), so such a user is created but cannot
get past sign-in until a mapping exists.

Re-running is safe: a user that already exists (same email, staff) is left exactly as it is, so a
password someone changed is never replaced. The downgrade deletes only these users and only while their
password is still the seeded one (their credential, membership and role go with them).

Revision ID: PWLOGIN_0004
Revises: TASK_0004
"""

import logging
import os
from collections.abc import Mapping, Sequence

import sqlalchemy as sa
from alembic import op

revision = "PWLOGIN_0004"
down_revision = "TASK_0004"
branch_labels = None
depends_on = None

# local: a developer's own database (same sign-in as dev and QA), and only when the connection goes to
# a local host: loopback, or the Postgres Service of the local kind cluster (infra/k8s/local).
ALLOWED_ENVIRONMENTS = ("local", "dev", "qa")
LOCAL_DATABASE_HOSTS = ("localhost", "127.0.0.1", "::1", "postgres.mckesson.svc.cluster.local")

_log = logging.getLogger("alembic.runtime.migration")

# argon2id of the shared test password, made with session_login.passwords.hash_password.
PASSWORD_HASH = "$argon2id$v=19$m=65536,t=3,p=4$3k0v+glf1r3PsexTP61cow$Bibmlnr3H2w7z85BmSvEoesyNim/eciSNy3ZBUZQ+WY"

STAFF_TENANT = "MCKESSON"  # the super tenant: its members see every tenant's data
ADMIN_TENANT = "MCKESSON"

# (email, display name, role, tenant code)
USERS: tuple[tuple[str, str, str, str], ...] = (
    ("mckesson_onb_spec@mck.com", "McKesson Onboarding Specialist", "onboarding.specialist", STAFF_TENANT),
    ("mckesson_onb_tl@mck.com", "McKesson Onboarding Team Lead", "onboarding.team_lead", STAFF_TENANT),
    ("mckesson_credit_spec@mck.com", "McKesson Credit Specialist", "credit.specialist", STAFF_TENANT),
    ("mckesson_credit_tl@mck.com", "McKesson Credit Team Lead", "credit.team_lead", STAFF_TENANT),
    ("mckesson_mdm_spec@mck.com", "McKesson MDM Specialist", "mdm.specialist", STAFF_TENANT),
    ("mckesson_mdm_tl@mck.com", "McKesson MDM Team Lead", "mdm.team_lead", STAFF_TENANT),
    ("mckesson_gpo_spec@mck.com", "McKesson GPO Specialist", "gpo.specialist", STAFF_TENANT),
    ("mckesson_gpo_tl@mck.com", "McKesson GPO Team Lead", "gpo.team_lead", STAFF_TENANT),
    ("mckesson_tech_spec@mck.com", "McKesson Technology Specialist", "technology.specialist", STAFF_TENANT),
    ("mckesson_tech_tl@mck.com", "McKesson Technology Team Lead", "technology.team_lead", STAFF_TENANT),
    ("mckesson_cs_spec@mck.com", "McKesson Customer Success Specialist", "customer_success.specialist", STAFF_TENANT),
    ("mckesson_cs_tl@mck.com", "McKesson Customer Success Team Lead", "customer_success.team_lead", STAFF_TENANT),
    ("mckesson_sales_ae@mck.com", "McKesson Sales Account Manager", "bd.sales_ae", STAFF_TENANT),
    ("mckesson_admin@mck.com", "McKesson Portal Admin", "portal.admin", ADMIN_TENANT),
)  # fmt: skip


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


def provision(
    bind: sa.engine.Connection, users: Sequence[tuple[str, str, str, str]], password_hash: str
) -> int:
    """Create each missing user with the given connection (the migration and its test both call
    this). Returns how many were created. Raises ValueError for a role or tenant that does not
    exist, with no personal data in the text."""
    if not password_hash.startswith("$argon2id$"):
        raise ValueError("the password hash must be an argon2id hash")
    created = 0
    for email, name, role, tenant_code in users:
        if _provision_one(bind, email, name, role, tenant_code, password_hash):
            created += 1
    return created


def _provision_one(
    bind: sa.engine.Connection,
    email: str,
    name: str,
    role: str,
    tenant_code: str,
    password_hash: str,
) -> bool:
    exists = bind.execute(
        sa.text(
            "SELECT 1 FROM onboard.\"user\" WHERE user_type = 'internal' AND lower(email) = lower(:e)"
        ),
        {"e": email},
    ).scalar()
    if exists is not None:
        _log.warning("role_test_user_skipped: the user already exists")
        return False

    tenant = bind.execute(
        sa.text(
            "SELECT uid FROM onboard.tenant WHERE tenant_code = :c AND tenant_type = 'internal'"
        ),
        {"c": tenant_code},
    ).scalar()
    if tenant is None:
        raise ValueError(f"the internal tenant {tenant_code} does not exist")
    group = bind.execute(
        sa.text("SELECT uid FROM onboard.auth_group WHERE group_name = :r"), {"r": role}
    ).scalar()
    if group is None:
        raise ValueError(f"the role {role} does not exist")

    uid = bind.execute(
        sa.text(
            'INSERT INTO onboard."user" (user_type, email, display_name, status) '
            "VALUES ('internal', :e, :n, 'active') RETURNING uid"
        ),
        {"e": email, "n": name},
    ).scalar()
    bind.execute(
        sa.text(
            "INSERT INTO onboard.user_tenant (user_uid, tenant_uid) VALUES (:u, :t) "
            "ON CONFLICT (user_uid, tenant_uid) DO NOTHING"
        ),
        {"u": uid, "t": tenant},
    )
    bind.execute(
        sa.text(
            "INSERT INTO onboard.user_group (user_uid, group_uid, tenant_uid) VALUES (:u, :g, :t) "
            "ON CONFLICT (user_uid, group_uid, tenant_uid) DO NOTHING"
        ),
        {"u": uid, "g": group, "t": tenant},
    )
    bind.execute(
        sa.text(
            "INSERT INTO onboard.user_credential (user_uid, password_hash) VALUES (:u, :h) "
            "ON CONFLICT (user_uid) DO NOTHING"
        ),
        {"u": uid, "h": password_hash},
    )
    return True


def remove(
    bind: sa.engine.Connection, users: Sequence[tuple[str, str, str, str]], password_hash: str
) -> None:
    """Delete the listed staff users this revision made: only those whose credential is still the
    seeded hash. A user that existed before, or whose password someone changed, is left alone
    (membership, role and credential go with a deleted user)."""
    if bind.execute(sa.text("SELECT to_regclass('onboard.user_credential')")).scalar() is None:
        # PWLOGIN_0001 makes the table in dev and QA only: a database that went up under another
        # environment has no table and none of this revision's users, so there is nothing to remove.
        _log.warning("role_test_users_remove_skipped: no user_credential table")
        return
    bind.execute(
        sa.text(
            "DELETE FROM onboard.\"user\" u WHERE u.user_type = 'internal' "
            "AND lower(u.email) = ANY(:emails) AND EXISTS (SELECT 1 FROM onboard.user_credential c "
            "WHERE c.user_uid = u.uid AND c.password_hash = :h)"
        ),
        {"emails": [u[0].lower() for u in users], "h": password_hash},
    )


def upgrade() -> None:
    if not runs_here(host=_host_if_local()):
        _log.warning("migration_skipped_environment_or_host: PWLOGIN_0004 upgrade does nothing here")
        return
    if (os.environ.get("PWLOGIN_SEED") or "").strip().lower() == "off":
        _log.warning("role_test_users_skipped: PWLOGIN_SEED=off")
        return
    created = provision(op.get_bind(), USERS, PASSWORD_HASH)
    _log.info("role_test_users_provisioned: created=%d listed=%d", created, len(USERS))


def downgrade() -> None:
    if not runs_here(host=_host_if_local()):
        _log.warning("migration_skipped_environment_or_host: PWLOGIN_0004 downgrade does nothing here")
        return
    remove(op.get_bind(), USERS, PASSWORD_HASH)
