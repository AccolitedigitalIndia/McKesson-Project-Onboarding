# ruff: noqa: E501
"""Database migration (Alembic), not a test: deletes the workflow version that ``WFR_0002`` replaced.

``WFR_0002`` publishes ``onboarding_v2`` version 2 and retires version 1. A retired version stays as a
row, and the database refuses to delete anything that is not a draft. This revision removes version 1
and everything the version owns (its steps, actions, dependencies, facts, milestones, pinned rules and
SLA targets), for the databases where it is not needed any more.

It deletes a version only when all of these are true; otherwise it logs ``workflow_version_delete_skipped``
with the reason and changes nothing:

* ``APPLY_WORKFLOW_RELEASES`` is true (the same flag as the releases);
* the version is **retired**: never the current one, never a published one;
* **no onboarding refers to it**: a case keeps the version it started on, so a version that a case runs is kept;
* the workflow's current version is a different one.

The guard triggers of the version's tables are switched off only for this transaction. The downgrade does
nothing: a deleted version cannot be restored (restore the database).

Revision ID: WFR_0003
Revises: WFR_0002
"""

from __future__ import annotations

import logging
import os

import sqlalchemy as sa
from alembic import op

revision = "WFR_0003"
down_revision = "WFR_0002"
branch_labels = None
depends_on = None

log = logging.getLogger("alembic.runtime.migration")

_WORKFLOW_KEY = "onboarding_v2"
_VERSION_NO = 1  # the version WFR_0002 retired

# the tables whose guard trigger refuses a change to a version that is not a draft
_GUARDS = (
    ("config.workflow_step", "workflow_step_guard_version"),
    ("config.fact_definition", "fact_definition_guard_version"),
    ("config.workflow_step_action", "workflow_step_action_guard_version"),
    ("config.dependency", "dependency_guard_version"),
    ("config.change_response", "change_response_guard_version"),
    ("config.workflow_step_clock_event", "workflow_step_clock_event_guard_version"),
    ("config.expiry_rule", "expiry_rule_guard_version"),
    ("config.dependency_fact", "dependency_fact_guard_version"),
    ("config.workflow_version_rule", "workflow_version_rule_guard_version"),
    ("config.workflow_version_sla_target", "workflow_version_sla_target_guard_version"),
    ("config.milestone", "milestone_guard_version"),
    ("config.workflow_version", "workflow_version_guard"),
)

_BY_STEP = "(SELECT s.uid FROM config.workflow_step s WHERE s.workflow_version_uid = :v)"
_BY_DEPENDENCY = (
    "(SELECT d.uid FROM config.dependency d WHERE d.workflow_step_uid IN " + _BY_STEP + ")"
)
# children first
_DELETES = (
    f"DELETE FROM config.dependency_fact WHERE dependency_uid IN {_BY_DEPENDENCY}",
    f"DELETE FROM config.expiry_rule WHERE dependency_uid IN {_BY_DEPENDENCY}",
    f"DELETE FROM config.dependency WHERE workflow_step_uid IN {_BY_STEP}",
    f"DELETE FROM config.change_response WHERE workflow_step_uid IN {_BY_STEP}",
    f"DELETE FROM config.workflow_step_clock_event WHERE workflow_step_uid IN {_BY_STEP}",
    f"DELETE FROM config.workflow_step_action WHERE workflow_step_uid IN {_BY_STEP}",
    "DELETE FROM config.milestone WHERE workflow_version_uid = :v",
    "DELETE FROM config.workflow_step WHERE workflow_version_uid = :v",
    "DELETE FROM config.fact_definition WHERE workflow_version_uid = :v",
    "DELETE FROM config.workflow_version_rule WHERE workflow_version_uid = :v",
    "DELETE FROM config.workflow_version_sla_target WHERE workflow_version_uid = :v",
    "DELETE FROM config.workflow_version WHERE uid = :v",
)


def _skip(reason: str, **fields: object) -> None:
    extra = " ".join(f"{k}={v}" for k, v in fields.items())
    log.warning(
        "workflow_version_delete_skipped workflow=%s version=%s reason=%s %s",
        _WORKFLOW_KEY,
        _VERSION_NO,
        reason,
        extra,
    )


def upgrade() -> None:
    if os.environ.get("APPLY_WORKFLOW_RELEASES", "").lower() not in ("1", "true", "yes"):
        _skip("APPLY_WORKFLOW_RELEASES_not_true")
        return
    bind = op.get_bind()
    found = bind.execute(
        sa.text(
            "SELECT v.uid, v.status FROM config.workflow_version v "
            "JOIN config.workflow w ON w.uid = v.workflow_uid "
            "WHERE w.workflow_key = :k AND v.version_no = :n"
        ),
        {"k": _WORKFLOW_KEY, "n": _VERSION_NO},
    ).first()
    if found is None:
        _skip("no_such_version")
        return
    version, status = found
    if status != "retired":
        _skip("not_retired", status=status)
        return
    cases = bind.execute(
        sa.text("SELECT count(*) FROM runtime.onboarding_case WHERE workflow_version_uid = :v"),
        {"v": version},
    ).scalar_one()
    if cases:
        _skip("in_use", onboardings=cases)
        return
    current = bind.execute(
        sa.text("SELECT 1 FROM config.workflow_current_version WHERE workflow_version_uid = :v"),
        {"v": version},
    ).first()
    if current is not None:
        _skip("is_current")
        return
    for table, trigger in _GUARDS:
        op.execute(f"ALTER TABLE {table} DISABLE TRIGGER {trigger}")
    for statement in _DELETES:
        bind.execute(sa.text(statement), {"v": version})
    # (an error above rolls the whole upgrade back, the triggers with it)
    for table, trigger in _GUARDS:
        op.execute(f"ALTER TABLE {table} ENABLE TRIGGER {trigger}")
    log.info("workflow_version_deleted workflow=%s version=%s", _WORKFLOW_KEY, _VERSION_NO)


def downgrade() -> None:
    # a deleted version cannot be restored
    pass
