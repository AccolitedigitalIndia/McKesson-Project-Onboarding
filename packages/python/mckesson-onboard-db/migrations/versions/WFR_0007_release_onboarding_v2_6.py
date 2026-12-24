# ruff: noqa: E501
"""Database migration (Alembic), not a test: releases onboarding_v2 version 6.

Flow v2.3: the answers of the Command Center to the open questions of v2.2 (shell account request, no approvals in Step 3, MDM without GPO, signing personas and optional guarantee, Technology and Customer Success sends; the Sales tasks of Step 1 carry a task payload)

Loads the frozen scripts of ``migrations/releases/onboarding_v2_6/`` (reference data that is missing, never
overwritten; the workflow) and publishes version 6, which becomes the
current one; version 5 is retired (its snapshot stays as a retired row). Cases keep the version they started on.

Statements that change rows that may already exist (each is limited as shown):

* 040_data_fields.sql: UPDATE config.data_field: only rows nobody edited since the seed, ie updated_by is the system user
* 071_onboarding_entities.sql: UPDATE config.workflow_step: only a draft workflow version (the database refuses changes to a published one)
* 071_onboarding_entities.sql: DELETE FROM config.workflow_step_action: only a draft workflow version (the database refuses changes to a published one)
* 071_onboarding_entities.sql: DELETE FROM config.dependency_fact: only a draft workflow version (the database refuses changes to a published one)
* 071_onboarding_entities.sql: DELETE FROM config.dependency: only a draft workflow version (the database refuses changes to a published one)
* 100_workflow_v2.sql: UPDATE config.event_prerequisite_action: only rows nobody edited since the seed, ie updated_by is the system user
* 100_workflow_v2.sql: UPDATE config.event_prerequisite_action: only rows nobody edited since the seed, ie updated_by is the system user
* 100_workflow_v2.sql: UPDATE config.event_prerequisite_action: only rows nobody edited since the seed, ie updated_by is the system user
* 100_workflow_v2.sql: DELETE FROM config.dependency_fact: only a draft workflow version (the database refuses changes to a published one)
* 100_workflow_v2.sql: DELETE FROM config.dependency: only a draft workflow version (the database refuses changes to a published one)
* 100_workflow_v2.sql: DELETE FROM config.workflow_step_action: only a draft workflow version (the database refuses changes to a published one)
* 100_workflow_v2.sql: UPDATE config.workflow_step: only a draft workflow version (the database refuses changes to a published one)

Applied only when ``APPLY_WORKFLOW_RELEASES`` is true (the migrate Job sets it); otherwise it logs
``workflow_release_skipped`` and records the revision without loading anything. To load it later:
``alembic downgrade <the revision before>`` (this does nothing to the data) and upgrade again with the
flag. Skipped when the version is already published or retired, and when no active internal user holds the
``portal.admin`` role (the approver): it then logs an error (``workflow_release_skipped ... reason=no_approver``)
and records itself, so create the first administrator and use the retry Job (``infra/devops/jobs/workflow-release-retry.yaml``)
to load it (a retry re-runs only this revision: an earlier release skipped for the same reason needs its own retry).
A draft with this version number made by a person is never loaded into: ``reason=draft_not_ours``. To go on,
delete that draft, or renumber it (the Configurator makes the next draft the next number), then run the retry Job. The
check runs under the workflow's row lock (``FOR UPDATE``, the lock the Configurator takes before it numbers a draft), so a
draft cannot appear between the check and the load.
The downgrade does nothing: a published version cannot be withdrawn.

Revision ID: WFR_0007
Revises: OPPEDIT_0001
"""

from __future__ import annotations

import logging
import os
from pathlib import Path

import sqlalchemy as sa
from alembic import op

revision = "WFR_0007"
down_revision = "OPPEDIT_0001"
branch_labels = None
depends_on = None

log = logging.getLogger("alembic.runtime.migration")

_RELEASE = "onboarding_v2_6"
_WORKFLOW_KEY = "onboarding_v2"
_VERSION_NO = 6
_REPLACES = 5  # the version retired by this release, or None
_SYSTEM_USER = "ffffffff-ffff-ffff-ffff-ffffffffffff"
_MCKESSON_TENANT = "00000000-0000-0000-0000-000000010000"
_PS_TENANT = "00000000-0000-0000-0000-000000020000"
_FOLDER = Path(__file__).resolve().parents[1] / "releases" / _RELEASE


def _statements(sql: str) -> list[str]:
    """Split a script into its statements: a semicolon outside a quoted string ends one; a ``--`` comment
    runs to the end of the line, outside a string. Each is run on its own (asyncpg takes one command per call)."""
    out: list[str] = []
    current: list[str] = []
    quoted = False
    i = 0
    while i < len(sql):
        char = sql[i]
        if quoted:
            current.append(char)
            quoted = char != "'"
        elif char == "'":
            quoted = True
            current.append(char)
        elif sql.startswith("--", i):
            while i < len(sql) and sql[i] != "\n":
                i += 1
            continue
        elif char == ";":
            statement = "".join(current).strip()
            if statement:
                out.append(statement)
            current = []
        else:
            current.append(char)
        i += 1
    tail = "".join(current).strip()
    if tail:
        out.append(tail)
    return out


def _restore_system_user(bind: sa.engine.Connection) -> None:
    """The release names the system user ("Workflow engine", migration 0003) as the author of every row it
    writes, and the audit foreign keys need that user to exist. A database that lost it (dev did) would make the
    first insert fail and roll the whole upgrade back, so it is put back exactly as 0003 and MTIS_0001 made it:
    the disabled internal user and its memberships of the McKesson and Provider Solutions tenants."""
    exists = bind.execute(
        sa.text('SELECT 1 FROM onboard."user" WHERE uid = :u'), {"u": _SYSTEM_USER}
    ).scalar_one_or_none()
    if exists:
        return
    bind.execute(
        sa.text(
            'INSERT INTO onboard."user" (uid, user_type, email, display_name, status) '
            "VALUES (:u, 'internal', 'workflow-engine@system.invalid', 'Workflow engine', 'disabled') "
            "ON CONFLICT (uid) DO NOTHING"
        ),
        {"u": _SYSTEM_USER},
    )
    bind.execute(
        sa.text(
            "INSERT INTO onboard.user_tenant (user_uid, tenant_uid) SELECT :u, t.uid FROM onboard.tenant t "
            "WHERE t.uid IN (:mck, :ps) ON CONFLICT (user_uid, tenant_uid) DO NOTHING"
        ),
        {"u": _SYSTEM_USER, "mck": _MCKESSON_TENANT, "ps": _PS_TENANT},
    )
    log.warning("system_user_restored release=%s user=%s", _RELEASE, _SYSTEM_USER)


def upgrade() -> None:
    if os.getenv("APPLY_WORKFLOW_RELEASES", "").strip().lower() not in ("1", "true", "yes"):
        log.warning("workflow_release_skipped release=%s reason=APPLY_WORKFLOW_RELEASES_not_true", _RELEASE)
        return
    bind = op.get_bind()
    # The workflow's row, the lock the Configurator takes before it numbers a new draft: nobody can add a version with this
    # number between the check below and the load. Held until the migration's transaction ends.
    # migrations/env.py sets lock_timeout for the whole run (MIGRATION_LOCK_TIMEOUT_SECONDS, default 120): a lock someone
    # else holds fails the deploy with an error and does not hang it. The load blocks drafting in the Configurator
    # (409 draft_busy) only for its own few seconds.
    bind.execute(sa.text("SELECT w.uid FROM config.workflow w WHERE w.workflow_key = :k FOR UPDATE"), {"k": _WORKFLOW_KEY})
    existing = bind.execute(
        sa.text(
            "SELECT v.status, v.created_by FROM config.workflow_version v JOIN config.workflow w ON w.uid = v.workflow_uid "
            "WHERE w.workflow_key = :k AND v.version_no = :n"
        ),
        {"k": _WORKFLOW_KEY, "n": _VERSION_NO},
    ).first()
    state = existing[0] if existing is not None else None
    if existing is not None and state == "draft" and str(existing[1]) != _SYSTEM_USER:
        # A person (the Configurator) already made a draft with this number: loading the release into it would
        # overwrite their work and publish it. The revision records itself; nothing is loaded.
        log.error(
            "workflow_release_skipped release=%s reason=draft_not_ours workflow=%s version=%s "
            "remedy=delete_or_renumber_the_draft_then_run_the_retry_job",
            _RELEASE,
            _WORKFLOW_KEY,
            _VERSION_NO,
        )
        return
    if state in ("published", "retired"):
        log.warning(
            "workflow_release_skipped release=%s reason=already_%s workflow=%s version=%s",
            _RELEASE,
            state,
            _WORKFLOW_KEY,
            _VERSION_NO,
        )
        return

    # An existing admin (role portal.admin) approves the version: no user is created. The earliest active
    # one, so the same person is chosen on every run. None -> the migration fails and nothing is recorded.
    # A revoked assignment or a deactivated role (SOFTDEL_0001) no longer qualifies; a database that has not
    # reached that revision yet has no such columns, so the filter is added only where they exist.
    soft_deleted = any(
        column["name"] == "is_active"
        for column in sa.inspect(bind).get_columns("user_group", schema="onboard")
    )
    # one, so the same person is chosen on every run. None -> the release is skipped: the error below is logged, nothing is loaded, and the revision still records itself (run-job.sh warns; the retry Job loads it).
    approver = bind.execute(
        sa.text(
            "SELECT u.uid FROM onboard.\"user\" u JOIN onboard.user_group ug ON ug.user_uid = u.uid "
            "JOIN onboard.auth_group g ON g.uid = ug.group_uid "
            "WHERE g.group_name = 'portal.admin' AND u.user_type = 'internal' AND u.status = 'active' "
            + ("AND ug.is_active AND g.is_active " if soft_deleted else "")
            + "ORDER BY u.created_at, u.uid LIMIT 1"
        )
    ).scalar_one_or_none()
    if approver is None:
        # Not an exception: it would roll back the whole upgrade (the password-login tables included) and stop every
        # deploy of the environment. The revision records itself; the Job's log carries this line (run-job.sh raises
        # it as a warning) and infra/devops/jobs/workflow-release-retry.yaml loads the release once an admin exists.
        log.error(
            "workflow_release_skipped release=%s reason=no_approver workflow=%s version=%s "
            "retry_from=OPPEDIT_0001",
            _RELEASE,
            _WORKFLOW_KEY,
            _VERSION_NO,
        )
        return

    _restore_system_user(bind)

    scripts = sorted(_FOLDER.glob("*.sql"))
    if not scripts:
        raise RuntimeError(f"No scripts in {_FOLDER}: the release {_RELEASE} cannot be loaded.")
    count = 0
    for script in scripts:
        for statement in _statements(script.read_text(encoding="utf-8")):
            # exec_driver_sql: the text is sent as it is (no :name parameters, no % escaping).
            bind.exec_driver_sql(statement.replace("__RELEASE_APPROVER__", str(approver)))
            count += 1

    retired = 0
    if _REPLACES is not None:
        retired = bind.execute(
            sa.text(
                "UPDATE config.workflow_version v SET status = 'retired', updated_by = :u "
                "FROM config.workflow w WHERE w.uid = v.workflow_uid AND w.workflow_key = :k "
                "AND v.version_no = :r AND v.status = 'published'"
            ),
            {"u": _SYSTEM_USER, "k": _WORKFLOW_KEY, "r": _REPLACES},
        ).rowcount
    log.info(
        "workflow_release_applied release=%s approver=%s scripts=%s statements=%s workflow=%s version=%s retired_version=%s retired=%s",
        _RELEASE,
        approver,
        len(scripts),
        count,
        _WORKFLOW_KEY,
        _VERSION_NO,
        _REPLACES,
        retired,
    )


def downgrade() -> None:
    log.warning(
        "workflow_release_downgrade_ignored release=%s reason=published_version_cannot_be_withdrawn",
        _RELEASE,
    )
