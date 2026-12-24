"""Database migration (Alembic), not a test: creates the ``system.wf_runner`` staff role (dev, QA).

``system.wf_runner`` is a staff role for people who work on the Workflow Test Console (``/wfr`` in
the staff app) and nothing else. It holds one permission, ``wf_runner.access``, which this
revision creates. The Runner admits a person who holds ``roles.manage`` (the administrator) or
``wf_runner.access`` (this role). That permission is the whole Runner, not only its screen: the
staff API (bff-internal ``/wfr/**``) and the worker's console APIs (raising events, clock moves,
trash, restore) are gated on the same two permissions. It does NOT reach the workflow definition:
the Configurator routes (``/wfr/configurator/**``, served by the configurator-service: edit,
approve, publish) need ``configurator.access``, which this role does not hold. Give it only to
people who may do all of the above on dev and QA test data.

**Runs only in the ``dev`` and ``qa`` environments, and in ``local`` against a local database
host** (loopback, or the Postgres Service of the local kind cluster), like PWLOGIN_0001 and
PWLOGIN_0002: anything else, including an unset ``ENVIRONMENT``, does nothing and says so in the
log. So the role and its permission never exist in production (the Runner is a development and
demo tool, and its switch, ``WF_RUNNER_UI``, is off there anyway). A permission that no database
holds grants nothing, so the code that checks it is harmless in production.

``PWLOGIN_SEED=off`` skips the role, as it skips PWLOGIN_0002's seed: it exists only for the test
suites, which need the role list as the earlier revisions leave it; it can switch seeding off, never
on, so it has no use in a deployment.

Re-running is safe (``ON CONFLICT`` guards; an existing role keeps its description and state). The
downgrade removes the mapping, the role and (unless another role was given it meanwhile) the
permission; a role that is held stops the downgrade with a message, so nobody silently loses access.

Revision ID: WFRUNNER_0001
Revises: WFR_0001
"""

import logging
import os
from collections.abc import Mapping

import sqlalchemy as sa
from alembic import op

revision = "WFRUNNER_0001"
down_revision = "WFR_0001"
branch_labels = None
depends_on = None

# local: a developer's own database (same sign-in as dev and QA), and only when the connection
# goes to a local host: loopback, or the Postgres Service of the local kind cluster.
ALLOWED_ENVIRONMENTS = ("local", "dev", "qa")
LOCAL_DATABASE_HOSTS = ("localhost", "127.0.0.1", "::1", "postgres.mckesson.svc.cluster.local")

ROLE = "system.wf_runner"
ROLE_TYPE = "internal"
ROLE_DESCRIPTION = "Uses the workflow Runner: its screen and everything it does (dev and QA only)"
PERMISSION = "wf_runner.access"
PERMISSION_DESCRIPTION = (
    "Use the workflow Runner (dev and QA only): open it, raise events, move an onboarding's clock, "
    "trash and restore onboardings (not the workflow definition: that is configurator.access)"
)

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


def create_role(bind: sa.engine.Connection) -> None:
    bind.execute(
        sa.text(
            "INSERT INTO onboard.auth_permission (code, description) VALUES (:c, :d) "
            "ON CONFLICT (code) DO NOTHING"
        ),
        {"c": PERMISSION, "d": PERMISSION_DESCRIPTION},
    )
    bind.execute(
        sa.text(
            "INSERT INTO onboard.auth_group (group_name, description, role_type) "
            "VALUES (:n, :d, :t) ON CONFLICT (group_name) DO NOTHING"
        ),
        {"n": ROLE, "d": ROLE_DESCRIPTION, "t": ROLE_TYPE},
    )
    bind.execute(
        sa.text(
            "INSERT INTO onboard.auth_group_permission (group_uid, permission_uid) "
            "SELECT g.uid, p.uid FROM onboard.auth_group g, onboard.auth_permission p "
            "WHERE g.group_name = :n AND p.code = :c "
            "ON CONFLICT (group_uid, permission_uid) DO NOTHING"
        ),
        {"n": ROLE, "c": PERMISSION},
    )


def remove_role(bind: sa.engine.Connection) -> None:
    held = bind.execute(
        sa.text(
            "SELECT count(*) FROM onboard.user_group ug "
            "JOIN onboard.auth_group g ON g.uid = ug.group_uid WHERE g.group_name = :n"
        ),
        {"n": ROLE},
    ).scalar_one()
    if held:
        raise RuntimeError(
            f"Cannot remove the {ROLE} role: {held} assignment(s) hold it. Remove them first."
        )
    bind.execute(
        sa.text(
            "DELETE FROM onboard.auth_group_permission WHERE group_uid IN "
            "(SELECT uid FROM onboard.auth_group WHERE group_name = :n)"
        ),
        {"n": ROLE},
    )
    bind.execute(sa.text("DELETE FROM onboard.auth_group WHERE group_name = :n"), {"n": ROLE})
    # The permission goes only when no other role was given it since (an administrator can map it to
    # a role in the admin UI): removing it would take that access away without a word.
    bind.execute(
        sa.text(
            "DELETE FROM onboard.auth_permission p WHERE p.code = :c AND NOT EXISTS "
            "(SELECT 1 FROM onboard.auth_group_permission gp WHERE gp.permission_uid = p.uid)"
        ),
        {"c": PERMISSION},
    )


def upgrade() -> None:
    if not runs_here(host=_host_if_local()):
        _log.warning("migration_skipped_environment_or_host: WFRUNNER_0001 upgrade is a no-op")
        return
    if (os.environ.get("PWLOGIN_SEED") or "").strip().lower() == "off":
        _log.warning("role_skipped: PWLOGIN_SEED=off")
        return
    create_role(op.get_bind())
    _log.info("role_created: role=%s permission=%s", ROLE, PERMISSION)


def downgrade() -> None:
    if not runs_here(host=_host_if_local()):
        _log.warning("migration_skipped_environment_or_host: WFRUNNER_0001 downgrade is a no-op")
        return
    remove_role(op.get_bind())
