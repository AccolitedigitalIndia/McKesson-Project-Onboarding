# ruff: noqa: E501
"""Database migration (Alembic), not a test: releases onboarding_v2 version 1.

Release 1, flow v2.1 (designdocs/wf/WF_V2_Flow.html): S01 ON SVOC, S02 Invitation, S03.

Loads the frozen scripts of ``migrations/releases/onboarding_v2_1/`` (reference data that is missing, never
overwritten; the workflow) and publishes version 1, which becomes the
current one; every older version stays published. Cases keep the version they started on.

Statements that rewrite rows that may already exist (``--allow-updates``):

* 040_data_fields.sql: UPDATE config.data_field SET inherit = false, updated_by = 'ffffffff-ffff-ffff-ffff-ffffffffffff' WHERE field_
* 071_onboarding_entities.sql: UPDATE config.workflow_step s SET done_when = '{"fact": "records_validated"}'::jsonb, updated_by = 'ffffffff-f
* 071_onboarding_entities.sql: DELETE FROM config.workflow_step_action a USING config.workflow_step s, config.workflow_version wv, config.wor
* 071_onboarding_entities.sql: DELETE FROM config.dependency_fact df USING config.dependency d, config.workflow_step s, config.workflow_versi
* 071_onboarding_entities.sql: DELETE FROM config.dependency d USING config.workflow_step s, config.workflow_version wv, config.workflow w WH
* 100_workflow_v2.sql: UPDATE config.event_prerequisite_action p SET params = '{"source": "lookup", "fields": ["lexisnexis_result", "
* 100_workflow_v2.sql: UPDATE config.event_prerequisite_action p SET params = '{"step": "S01", "reset_values": ["lexisnexis_failed",
* 100_workflow_v2.sql: DELETE FROM config.dependency_fact WHERE dependency_uid IN ( SELECT d.uid FROM config.dependency d JOIN config
* 100_workflow_v2.sql: DELETE FROM config.dependency WHERE workflow_step_uid IN ( SELECT s.uid FROM config.workflow_step s JOIN confi
* 100_workflow_v2.sql: DELETE FROM config.workflow_step_action WHERE workflow_step_uid IN ( SELECT s.uid FROM config.workflow_step s

Applied only when ``APPLY_WORKFLOW_RELEASES`` is true (the migrate Job sets it); otherwise it logs
``workflow_release_skipped`` and records the revision without loading anything. To load it later:
``alembic downgrade <the revision before>`` (this does nothing to the data) and upgrade again with the
flag. Skipped when the version is already published or retired, and when no active internal user holds the
``portal.admin`` role (the approver): it then logs an error (``workflow_release_skipped ... reason=no_approver``)
and records itself, so create the first administrator and use the retry Job (``infra/devops/jobs/workflow-release-retry.yaml``)
to load it. The downgrade does nothing: a published version cannot be withdrawn.

Revision ID: WFR_0001
Revises: PWLOGIN_0002
"""

from __future__ import annotations

import logging
import os
from pathlib import Path

import sqlalchemy as sa
from alembic import op

revision = "WFR_0001"
down_revision = "PWLOGIN_0002"
branch_labels = None
depends_on = None

log = logging.getLogger("alembic.runtime.migration")

_RELEASE = "onboarding_v2_1"
_WORKFLOW_KEY = "onboarding_v2"
_VERSION_NO = 1
_REPLACES = None  # the version retired by this release, or None
_SYSTEM_USER = "ffffffff-ffff-ffff-ffff-ffffffffffff"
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


def upgrade() -> None:
    if os.getenv("APPLY_WORKFLOW_RELEASES", "").strip().lower() not in ("1", "true", "yes"):
        log.warning(
            "workflow_release_skipped release=%s reason=APPLY_WORKFLOW_RELEASES_not_true", _RELEASE
        )
        return
    bind = op.get_bind()
    state = bind.execute(
        sa.text(
            "SELECT v.status FROM config.workflow_version v JOIN config.workflow w ON w.uid = v.workflow_uid "
            "WHERE w.workflow_key = :k AND v.version_no = :n"
        ),
        {"k": _WORKFLOW_KEY, "n": _VERSION_NO},
    ).scalar_one_or_none()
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
    approver = bind.execute(
        sa.text(
            'SELECT u.uid FROM onboard."user" u JOIN onboard.user_group ug ON ug.user_uid = u.uid '
            "JOIN onboard.auth_group g ON g.uid = ug.group_uid "
            "WHERE g.group_name = 'portal.admin' AND u.user_type = 'internal' AND u.status = 'active' "
            "ORDER BY u.created_at, u.uid LIMIT 1"
        )
    ).scalar_one_or_none()
    if approver is None:
        # Not an exception: it would roll back the whole upgrade (the password-login tables included) and stop every
        # deploy of the environment. The revision records itself; the Job's log carries this line (run-job.sh raises
        # it as a warning) and infra/devops/jobs/workflow-release-retry.yaml loads the release once an admin exists.
        log.error(
            "workflow_release_skipped release=%s reason=no_approver workflow=%s version=%s "
            "retry_from=PWLOGIN_0002",
            _RELEASE,
            _WORKFLOW_KEY,
            _VERSION_NO,
        )
        return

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
