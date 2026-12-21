"""The Configurator's data: read a workflow version, clone it, edit the draft, approve, publish.

The workflow lives in the ``config`` schema. A *published* version never changes (the database
refuses it); to change a workflow an author clones the current version to a **draft**, edits the
draft, validates it, a **second person approves**, and publish builds the snapshot the controller
reads and makes the version current. Nothing here is live until publish.

Edits are limited to a whitelist of columns per table; every change writes a row to
``config.config_change_log`` (old and new values, no personal data lives in the configuration).
No function here does I/O other than SQL. Nothing is committed: the route commits.
"""

from __future__ import annotations

import json
import re
import uuid
from typing import Any

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession
from workflow_engine import step2_settings as step2
from workflow_engine import task_clocks as taskclocks

from app import sla_rules as slarules
from app.constants import SYSTEM

# The author of an edit made with no person behind it: the local Runner (no sign-in). A signed-in
# person is recorded as themselves (``ConfiguratorRepository(author=..., approver=...)``).
AUTHOR = SYSTEM
# The Runner's second person. The database refuses an approval by the author, so the Runner approves
# as this seeded user (``005_dev_users.sql``); a signed-in approver is recorded as themselves, and
# the database still refuses one who authored the draft.
APPROVER = "00000000-0000-0000-0002-000000000001"

# table -> {column: kind}; kind is "text", "int", "bool", "json" or "list" (text[])
EDITABLE: dict[str, dict[str, str]] = {
    "workflow_step": {
        "name": "text",
        "who": "list",
        "done_when": "json",
        "enabled": "bool",
        "group_label": "text",
        "position": "int",
        "description": "text",
        "documents": "json",
    },
    "dependency": {"label": "text", "condition": "json", "is_material": "bool", "position": "int"},
    "workflow_step_action": {"fires_when": "text", "position": "int", "params": "json"},
    "fact_definition": {"label": "text", "expression": "json", "description": "text"},
    "milestone": {"label": "text", "function_label": "text", "position": "int", "fact_key": "text"},
}


def _param(kind: str, value: Any) -> Any:
    if kind == "json":
        return json.dumps(value)
    if kind == "list":
        return list(value)
    return value


def _loads(value: Any) -> Any:
    return json.loads(value) if isinstance(value, str) else value


# The snapshot the controller reads, built from the version's rows. The same document the dev
# publish script (itests/db/publish/090_publish.sql) builds; here for any version.
SNAPSHOT_SQL = """
SELECT jsonb_build_object(
  'workflow_key', w.workflow_key,
  'version_no', v.version_no,
  'rule_versions', (
    SELECT coalesce(jsonb_agg(jsonb_build_object('rule', r.rule_key, 'version', rv.version_no,
                                                 'kind', r.kind, 'expression', rv.expression)
                             ORDER BY r.rule_key), '[]'::jsonb)
    FROM config.workflow_version_rule p
    JOIN config.rule r ON r.uid = p.rule_uid
    JOIN config.rule_version rv ON rv.uid = p.rule_version_uid
    WHERE p.workflow_version_uid = v.uid),
  'sla_targets', (
    SELECT coalesce(jsonb_agg(jsonb_build_object('clock', c.clock_key, 'scope', t.config_scope,
                                                 'target', t.target_duration::text,
                                                 'warn_after', t.warn_after::text,
                                                 'business_hours', t.business_hours,
                                                 'calendar', cal.calendar_key)
                             ORDER BY c.clock_key), '[]'::jsonb)
    FROM config.workflow_version_sla_target p
    JOIN config.sla_target t ON t.uid = p.sla_target_uid
    JOIN config.sla_clock c ON c.uid = t.clock_uid
    LEFT JOIN config.calendar cal ON cal.uid = t.calendar_uid
    WHERE p.workflow_version_uid = v.uid),
  'facts', (
    SELECT coalesce(jsonb_agg(jsonb_build_object('fact_key', f.fact_key, 'label', f.label,
                                                 'scope', f.scope, 'rule', r.rule_key,
                                                 'expression', f.expression)
                             ORDER BY f.fact_key), '[]'::jsonb)
    FROM config.fact_definition f
    LEFT JOIN config.rule r ON r.uid = f.rule_uid
    WHERE f.workflow_version_uid = v.uid),
  'steps', (
    SELECT coalesce(jsonb_agg(jsonb_build_object(
      'code', s.code, 'step_key', s.step_key, 'name', s.name, 'scope', s.scope,
      'who', to_jsonb(s.who), 'enabled', s.enabled, 'done_when', s.done_when,
      'documents', s.documents,
      'dependencies', (
        SELECT coalesce(jsonb_agg(jsonb_build_object(
          'label', d.label, 'condition', d.condition, 'is_material', d.is_material,
          'expiry', (SELECT jsonb_build_object('counts_from_document_type', dt.type_key,
                                               'max_age', e.max_age::text,
                                               'on_expiry', e.on_expiry)
                     FROM config.expiry_rule e
                     JOIN config.document_type dt ON dt.uid = e.counts_from_document_type_uid
                     WHERE e.dependency_uid = d.uid)) ORDER BY d.position), '[]'::jsonb)
        FROM config.dependency d WHERE d.workflow_step_uid = s.uid),
      'actions', (
        SELECT coalesce(jsonb_agg(jsonb_build_object(
          'position', a.position, 'fires_when', a.fires_when, 'action_type', a.action_type,
          'adapter_operation', ad.adapter_key || '.' || o.operation_key,
          'template', t.template_key, 'audience', au.audience_key, 'params', a.params,
          'param_schema', o.param_schema) ORDER BY a.position), '[]'::jsonb)
        FROM config.workflow_step_action a
        LEFT JOIN config.adapter_operation o ON o.uid = a.adapter_operation_uid
        LEFT JOIN config.adapter ad ON ad.uid = o.adapter_uid
        LEFT JOIN config.notification_template t ON t.uid = a.notification_template_uid
        LEFT JOIN config.notification_audience au ON au.uid = a.notification_audience_uid
        WHERE a.workflow_step_uid = s.uid),
      'change_response', (
        SELECT jsonb_build_object('response_automated', c.response_automated,
                                  'response_with_person', c.response_with_person,
                                  'response_committed', c.response_committed,
                                  'freezes_inputs', c.freezes_inputs,
                                  'freeze_note', c.freeze_note)
        FROM config.change_response c WHERE c.workflow_step_uid = s.uid),
      'clock_events', (
        SELECT coalesce(jsonb_agg(jsonb_build_object('fires_when', ce.fires_when,
                                                     'milestone', m.milestone_key,
                                                     'clock', ck.clock_key, 'effect', ce.effect)
                                  ORDER BY m.milestone_key), '[]'::jsonb)
        FROM config.workflow_step_clock_event ce
        JOIN config.sla_milestone m ON m.uid = ce.sla_milestone_uid
        JOIN config.sla_clock ck ON ck.uid = m.clock_uid
        WHERE ce.workflow_step_uid = s.uid)
    ) ORDER BY s.position), '[]'::jsonb)
    FROM config.workflow_step s WHERE s.workflow_version_uid = v.uid),
  'parameters', (
    SELECT coalesce(jsonb_object_agg(p.param_key, jsonb_build_object('value', p.value_text,
                                                                     'unit', p.unit)), '{}'::jsonb)
    FROM config.config_parameter p WHERE p.config_scope = w.config_scope),
  'data_fields', (
    SELECT coalesce(jsonb_agg(jsonb_build_object('field_key', d.field_key, 'data_type', d.data_type,
                                                 'writer_role', d.writer_role)
                             ORDER BY d.field_key), '[]'::jsonb)
    FROM config.data_field d),
  'document_types', (
    SELECT coalesce(jsonb_agg(dt.type_key ORDER BY dt.type_key), '[]'::jsonb)
    FROM config.document_type dt),
  'document_names', (
    SELECT coalesce(jsonb_object_agg(dt.type_key, dt.name), '{}'::jsonb)
    FROM config.document_type dt),
  'document_owners', (
    SELECT coalesce(jsonb_object_agg(dt.type_key, dt.owner_role), '{}'::jsonb)
    FROM config.document_type dt WHERE dt.owner_role IS NOT NULL),
  'calendars', (
    SELECT coalesce(jsonb_agg(jsonb_build_object(
      'calendar', cal.calendar_key, 'time_zone', cal.time_zone,
      'working_periods', (SELECT coalesce(jsonb_agg(jsonb_build_object(
                            'weekday', wp.weekday, 'opens', wp.opens::text,
                            'closes', wp.closes::text) ORDER BY wp.weekday, wp.opens), '[]'::jsonb)
                          FROM config.calendar_working_period wp WHERE wp.calendar_uid = cal.uid),
      'holidays', (SELECT coalesce(jsonb_agg(jsonb_build_object(
                     'date', h.holiday_date, 'opens', h.opens::text, 'closes', h.closes::text,
                     'name', h.name) ORDER BY h.holiday_date), '[]'::jsonb)
                   FROM config.calendar_holiday h WHERE h.calendar_uid = cal.uid)
    ) ORDER BY cal.calendar_key), '[]'::jsonb)
    FROM config.calendar cal)
) AS snapshot
FROM config.workflow_version v JOIN config.workflow w ON w.uid = v.workflow_uid
WHERE v.uid = :v
"""


# The columns of every config table a version clone copies, in the database's order. It stands in
# for a query on information_schema: itests/test_clone_columns.py fails when it differs from the
# database.
_AUDIT = ("uid", "created_at", "updated_at", "created_by", "updated_by", "retention_days")
_CLONE_COLUMNS: dict[str, tuple[str, ...]] = {
    "change_response": (
        *_AUDIT,
        "workflow_step_uid",
        "response_automated",
        "response_with_person",
        "response_committed",
        "freezes_inputs",
        "freeze_note",
    ),
    "dependency": (
        *_AUDIT,
        "workflow_step_uid",
        "label",
        "condition",
        "expression_language",
        "is_material",
        "position",
    ),
    "dependency_fact": (*_AUDIT, "dependency_uid", "fact_definition_uid"),
    "expiry_rule": (
        *_AUDIT,
        "dependency_uid",
        "counts_from_field_uid",
        "counts_from_document_type_uid",
        "max_age",
        "on_expiry",
    ),
    "fact_definition": (
        *_AUDIT,
        "workflow_version_uid",
        "fact_key",
        "label",
        "scope",
        "expression",
        "expression_language",
        "rule_uid",
        "description",
    ),
    "milestone": (
        *_AUDIT,
        "workflow_version_uid",
        "function_key",
        "function_label",
        "function_position",
        "position",
        "milestone_key",
        "label",
        "fact_key",
    ),
    "workflow_step": (
        *_AUDIT,
        "workflow_version_uid",
        "step_key",
        "code",
        "name",
        "scope",
        "who",
        "done_when",
        "expression_language",
        "group_label",
        "position",
        "enabled",
        "description",
        "documents",
        "when_satisfied",
    ),
    "workflow_step_action": (
        *_AUDIT,
        "workflow_step_uid",
        "position",
        "fires_when",
        "action_type",
        "queue_uid",
        "adapter_operation_uid",
        "notification_template_uid",
        "notification_audience_uid",
        "params",
    ),
    "workflow_step_clock_event": (
        *_AUDIT,
        "workflow_step_uid",
        "fires_when",
        "sla_milestone_uid",
        "effect",
    ),
    "workflow_version": (
        *_AUDIT,
        "workflow_uid",
        "version_no",
        "status",
        "approved_by",
        "approved_at",
        "published_at",
        "definition_snapshot",
        "snapshot_sha256",
    ),
    "workflow_version_rule": (*_AUDIT, "workflow_version_uid", "rule_uid", "rule_version_uid"),
    "workflow_version_sla_target": (*_AUDIT, "workflow_version_uid", "sla_target_uid"),
}


# How long a call waits for the row lock of a workflow (a draft being made, or a publish).
LOCK_TIMEOUT = "5s"
LOCK_NOT_AVAILABLE = "55P03"


def is_lock_timeout(exc: BaseException) -> bool:
    """Whether a database error is "could not obtain the lock in time" (SQLSTATE 55P03)."""
    orig = getattr(exc, "orig", None) or exc
    code = getattr(orig, "sqlstate", None) or getattr(orig, "pgcode", None)
    return code == LOCK_NOT_AVAILABLE or "lock timeout" in str(orig).lower()


class ConfiguratorRepository:
    def __init__(
        self, session: AsyncSession, author: str = AUTHOR, approver: str = APPROVER
    ) -> None:
        self.session = session
        self.author = author
        self.approver = approver

    # ------------------------------------------------------------------ read
    async def workflows(self) -> list[dict[str, Any]]:
        rows = await self.session.execute(
            text(
                "SELECT w.uid, w.workflow_key, w.name, w.config_scope, v.uid, v.version_no, "
                "v.status, v.published_at, (cv.workflow_version_uid = v.uid) AS is_current "
                "FROM config.workflow w JOIN config.workflow_version v ON v.workflow_uid = w.uid "
                "LEFT JOIN config.workflow_current_version cv ON cv.workflow_uid = w.uid "
                "ORDER BY w.workflow_key, v.version_no DESC"
            )
        )
        out: dict[uuid.UUID, dict[str, Any]] = {}
        for w_uid, key, name, scope, v_uid, no, status, published, current in rows:
            wf = out.setdefault(
                w_uid,
                {
                    "workflow_id": w_uid,
                    "workflow_key": key,
                    "name": name,
                    "scope": scope,
                    "versions": [],
                },
            )
            wf["versions"].append(
                {
                    "version_id": v_uid,
                    "version_no": no,
                    "status": status,
                    "published_at": published,
                    "is_current": bool(current),
                }
            )
        return list(out.values())

    async def version(self, version_uid: uuid.UUID) -> dict[str, Any] | None:
        head = (
            await self.session.execute(
                text(
                    "SELECT v.uid, w.workflow_key, w.name, v.version_no, v.status, v.approved_at "
                    "FROM config.workflow_version v "
                    "JOIN config.workflow w ON w.uid = v.workflow_uid "
                    "WHERE v.uid = :v"
                ),
                {"v": version_uid},
            )
        ).first()
        if head is None:
            return None
        steps = (
            await self.session.execute(
                text(
                    "SELECT uid, code, step_key, name, scope, who, done_when, enabled, "
                    "group_label, position, description, documents FROM config.workflow_step "
                    "WHERE workflow_version_uid = :v ORDER BY position, code"
                ),
                {"v": version_uid},
            )
        ).all()
        deps = await self.session.execute(
            text(
                "SELECT d.uid, d.workflow_step_uid, d.label, d.condition, d.is_material, "
                "d.position FROM config.dependency d JOIN config.workflow_step s "
                "ON s.uid = d.workflow_step_uid WHERE s.workflow_version_uid = :v "
                "ORDER BY d.position"
            ),
            {"v": version_uid},
        )
        actions = await self.session.execute(
            text(
                "SELECT a.uid, a.workflow_step_uid, a.position, a.fires_when, a.action_type, "
                "ad.adapter_key || '.' || o.operation_key, t.template_key, "
                "au.audience_key, a.params FROM config.workflow_step_action a "
                "JOIN config.workflow_step s ON s.uid = a.workflow_step_uid "
                "LEFT JOIN config.adapter_operation o ON o.uid = a.adapter_operation_uid "
                "LEFT JOIN config.adapter ad ON ad.uid = o.adapter_uid "
                "LEFT JOIN config.notification_template t ON t.uid = a.notification_template_uid "
                "LEFT JOIN config.notification_audience au ON au.uid = a.notification_audience_uid "
                "WHERE s.workflow_version_uid = :v ORDER BY a.position"
            ),
            {"v": version_uid},
        )
        facts = (
            await self.session.execute(
                text(
                    "SELECT f.uid, f.fact_key, f.label, f.scope, f.expression, r.rule_key, "
                    "f.description FROM config.fact_definition f "
                    "LEFT JOIN config.rule r ON r.uid = f.rule_uid "
                    "WHERE f.workflow_version_uid = :v ORDER BY f.fact_key"
                ),
                {"v": version_uid},
            )
        ).all()
        milestones = (
            await self.session.execute(
                text(
                    "SELECT uid, function_key, function_label, function_position, position, "
                    "milestone_key, label, fact_key FROM config.milestone "
                    "WHERE workflow_version_uid = :v ORDER BY function_position, position"
                ),
                {"v": version_uid},
            )
        ).all()
        deps_by: dict[uuid.UUID, list[dict[str, Any]]] = {}
        for uid, step, label, cond, material, pos in deps:
            deps_by.setdefault(step, []).append(
                {
                    "id": uid,
                    "label": label,
                    "condition": _loads(cond),
                    "is_material": material,
                    "position": pos,
                }
            )
        acts_by: dict[uuid.UUID, list[dict[str, Any]]] = {}
        for uid, step, pos, fires, kind, op, tpl, aud, params in actions:
            acts_by.setdefault(step, []).append(
                {
                    "id": uid,
                    "position": pos,
                    "fires_when": fires,
                    "action_type": kind,
                    "adapter_operation": op,
                    "template": tpl,
                    "audience": aud,
                    "params": _loads(params),
                }
            )
        return {
            "version_id": head[0],
            "workflow_key": head[1],
            "name": head[2],
            "version_no": head[3],
            "status": head[4],
            "approved_at": head[5],
            "editable": head[4] == "draft",
            "steps": [
                {
                    "id": s[0],
                    "code": s[1],
                    "step_key": s[2],
                    "name": s[3],
                    "scope": s[4],
                    "who": list(s[5]),
                    "done_when": _loads(s[6]),
                    "enabled": s[7],
                    "group_label": s[8],
                    "position": s[9],
                    "description": s[10],
                    "documents": _loads(s[11]),
                    "dependencies": deps_by.get(s[0], []),
                    "actions": acts_by.get(s[0], []),
                }
                for s in steps
            ],
            "facts": [
                {
                    "id": f[0],
                    "fact_key": f[1],
                    "label": f[2],
                    "scope": f[3],
                    "expression": _loads(f[4]),
                    "rule": f[5],
                    "description": f[6],
                }
                for f in facts
            ],
            "milestones": [
                {
                    "id": m[0],
                    "function_key": m[1],
                    "function_label": m[2],
                    "function_position": m[3],
                    "position": m[4],
                    "milestone_key": m[5],
                    "label": m[6],
                    "fact_key": m[7],
                }
                for m in milestones
            ],
        }

    async def _wait_at_most(self) -> None:
        """Bound the wait for the version row lock taken next (``LOCK_TIMEOUT``; a
        ``LockNotAvailable`` error then, which the routes answer 409 ``draft_busy``)."""
        await self.session.execute(text(f"SET LOCAL lock_timeout = '{LOCK_TIMEOUT}'"))

    async def status(self, version_uid: uuid.UUID, *, lock: bool = True) -> str | None:
        """The version's status. With ``lock`` (the default) its row is locked FOR UPDATE until this
        transaction ends: an approval or a publish then cannot overlap an edit (edits take the row
        FOR SHARE). ``lock=False`` is a plain read, which never waits for an edit and never holds
        anything (it may be a moment stale): for the calls that only report, such as validate."""
        if lock:
            await self._wait_at_most()
        row = (
            await self.session.execute(
                text(
                    "SELECT status FROM config.workflow_version WHERE uid = :v"
                    + (" FOR UPDATE" if lock else "")
                ),
                {"v": version_uid},
            )
        ).first()
        return str(row[0]) if row else None

    async def row_version_status(self, table: str, row_uid: uuid.UUID) -> str | None:
        """The status of the version a row of ``table`` (an editable one) belongs to; None when
        there is no such row. The version's row is locked FOR SHARE until this transaction ends, so
        an approval (FOR UPDATE) waits for this edit, or this edit sees the version approved."""
        sql = _VERSION_OF_ROW[table] + " FOR SHARE OF v"
        await self._wait_at_most()
        row = (await self.session.execute(text(sql), {"u": row_uid})).first()
        return str(row[0]) if row else None

    # ------------------------------------------------------------------ draft
    async def lock_workflow(self, workflow_key: str) -> bool:
        """Take the workflow's row for this transaction, so that two people asking for its draft
        at once are served one after the other (the second finds the first's draft). It waits at
        most ``LOCK_TIMEOUT`` for the other call (a ``LockNotAvailable`` error then, which the route
        answers 409 ``draft_busy``): a stuck call must not hold every publish behind it."""
        await self.session.execute(text(f"SET LOCAL lock_timeout = '{LOCK_TIMEOUT}'"))
        row = (
            await self.session.execute(
                text("SELECT uid FROM config.workflow WHERE workflow_key = :k FOR UPDATE"),
                {"k": workflow_key},
            )
        ).first()
        # the clone's inserts stay bounded too (same wait; a timeout there is the same 409)
        await self.session.execute(text(f"SET LOCAL lock_timeout = '{LOCK_TIMEOUT}'"))
        return row is not None

    async def draft_for(self, workflow_key: str) -> uuid.UUID | None:
        row = (
            await self.session.execute(
                text(
                    "SELECT v.uid FROM config.workflow_version v JOIN config.workflow w "
                    "ON w.uid = v.workflow_uid WHERE w.workflow_key = :k "
                    "AND v.status IN ('draft', 'in_review', 'approved') "
                    "ORDER BY v.version_no DESC LIMIT 1"
                ),
                {"k": workflow_key},
            )
        ).first()
        return row[0] if row else None

    async def latest_version(self, workflow_key: str) -> tuple[uuid.UUID, uuid.UUID, int] | None:
        """(workflow uid, the newest version's uid, its number)."""
        row = (
            await self.session.execute(
                text(
                    "SELECT w.uid, v.uid, v.version_no FROM config.workflow_version v "
                    "JOIN config.workflow w ON w.uid = v.workflow_uid WHERE w.workflow_key = :k "
                    "ORDER BY v.version_no DESC LIMIT 1"
                ),
                {"k": workflow_key},
            )
        ).first()
        return (row[0], row[1], row[2]) if row else None

    async def clone_version(
        self, source: uuid.UUID, workflow_uid: uuid.UUID, number: int
    ) -> uuid.UUID:
        """A new draft that is a copy of ``source``: steps, dependencies, actions, change
        responses, expiry rules, clock events, facts, and the rule and SLA pins."""
        new_version = await self._clone_one(
            "workflow_version",
            "uid = :s",
            {"s": source},
            {
                "workflow_uid": workflow_uid,
                "version_no": number,
                "status": "draft",
                "approved_by": None,
                "approved_at": None,
                "published_at": None,
                "definition_snapshot": None,
                "snapshot_sha256": None,
            },
        )
        v = new_version[0]
        step_map: dict[uuid.UUID, uuid.UUID] = {}
        for old, new in await self._clone_many(
            "workflow_step",
            "workflow_version_uid = :s",
            {"s": source},
            {"workflow_version_uid": v},
        ):
            step_map[old] = new
        fact_map = dict(
            await self._clone_many(
                "fact_definition",
                "workflow_version_uid = :s",
                {"s": source},
                {"workflow_version_uid": v},
            )
        )
        # the milestones name facts by key, so they are copied after the facts
        await self._clone_many(
            "milestone", "workflow_version_uid = :s", {"s": source}, {"workflow_version_uid": v}
        )
        dep_map: dict[uuid.UUID, uuid.UUID] = {}
        for old_step, new_step in step_map.items():
            for old, new in await self._clone_many(
                "dependency",
                "workflow_step_uid = :s",
                {"s": old_step},
                {"workflow_step_uid": new_step},
            ):
                dep_map[old] = new
            await self._clone_many(
                "workflow_step_action",
                "workflow_step_uid = :s",
                {"s": old_step},
                {"workflow_step_uid": new_step},
            )
            await self._clone_many(
                "change_response",
                "workflow_step_uid = :s",
                {"s": old_step},
                {"workflow_step_uid": new_step},
            )
            await self._clone_many(
                "workflow_step_clock_event",
                "workflow_step_uid = :s",
                {"s": old_step},
                {"workflow_step_uid": new_step},
            )
        for old_dep, new_dep in dep_map.items():
            await self._clone_many(
                "expiry_rule", "dependency_uid = :s", {"s": old_dep}, {"dependency_uid": new_dep}
            )
            for (fact_uid,) in (
                await self.session.execute(
                    text(
                        "SELECT fact_definition_uid FROM config.dependency_fact "
                        "WHERE dependency_uid = :d"
                    ),
                    {"d": old_dep},
                )
            ).all():
                await self._clone_many(
                    "dependency_fact",
                    "dependency_uid = :s AND fact_definition_uid = :f",
                    {"s": old_dep, "f": fact_uid},
                    {"dependency_uid": new_dep, "fact_definition_uid": fact_map[fact_uid]},
                )
        await self._clone_many(
            "workflow_version_rule",
            "workflow_version_uid = :s",
            {"s": source},
            {"workflow_version_uid": v},
        )
        await self._clone_many(
            "workflow_version_sla_target",
            "workflow_version_uid = :s",
            {"s": source},
            {"workflow_version_uid": v},
        )
        await self._log(
            "workflow_version", v, "insert", None, {"cloned_from": str(source), "no": number}
        )
        return v

    @staticmethod
    def _columns(table: str) -> list[str]:
        """The columns of a table the clone copies (``_CLONE_COLUMNS``: a test keeps it equal to
        the database, so a new column is never silently left out of a clone)."""
        return list(_CLONE_COLUMNS[table])

    async def _clone_many(
        self, table: str, where: str, args: dict[str, Any], overrides: dict[str, Any]
    ) -> list[tuple[uuid.UUID, uuid.UUID]]:
        """Copy every row matching ``where``; returns (old uid, new uid) for tables with a uid."""
        cols = self._columns(table)
        has_uid = "uid" in cols
        rows = (
            (
                await self.session.execute(
                    text(f"SELECT {', '.join(cols)} FROM config.{table} WHERE {where}"), args
                )
            )
            .mappings()
            .all()
        )
        done: list[tuple[uuid.UUID, uuid.UUID]] = []
        for row in rows:
            new = await self._insert_copy(table, cols, dict(row), overrides, has_uid)
            if has_uid:
                done.append((row["uid"], new))
        return done

    async def _clone_one(
        self, table: str, where: str, args: dict[str, Any], overrides: dict[str, Any]
    ) -> tuple[uuid.UUID]:
        copied = await self._clone_many(table, where, args, overrides)
        return (copied[0][1],)

    async def _insert_copy(
        self,
        table: str,
        cols: list[str],
        row: dict[str, Any],
        overrides: dict[str, Any],
        has_uid: bool,
    ) -> uuid.UUID:
        new_uid = uuid.uuid4()
        values: dict[str, Any] = {}
        for c in cols:
            if c in ("created_at", "updated_at"):
                continue
            values[c] = row[c]
        if has_uid:
            values["uid"] = new_uid
        for audit in ("created_by", "updated_by"):
            if audit in values:
                values[audit] = self.author
        values.update(overrides)
        names = list(values)
        jsonb = _JSONB.get(table, ())
        markers = [f"CAST(:{n} AS jsonb)" if n in jsonb else f":{n}" for n in names]
        sql = f"INSERT INTO config.{table} ({', '.join(names)}) VALUES ({', '.join(markers)})"
        params = {}
        for n, val in values.items():
            params[n] = (
                json.dumps(val)
                if isinstance(val, dict | list) and n in _JSONB.get(table, ())
                else val
            )
        await self.session.execute(text(sql), params)
        return new_uid

    # ------------------------------------------------------------------ edit
    async def update(self, table: str, uid: uuid.UUID, changes: dict[str, Any]) -> bool:
        """Change the whitelisted columns of one row. False if there is no such row."""
        allowed = EDITABLE[table]
        sets, params = [], {"u": uid, "sys": self.author}
        for column, value in changes.items():
            kind = allowed[column]
            marker = f"CAST(:{column} AS jsonb)" if kind == "json" else f":{column}"
            sets.append(f"{column} = {marker}")
            params[column] = _param(kind, value)
        old = (
            await self.session.execute(
                text(f"SELECT to_jsonb(t) FROM config.{table} t WHERE uid = :u"), {"u": uid}
            )
        ).scalar_one_or_none()
        if old is None:
            return False
        await self.session.execute(
            text(f"UPDATE config.{table} SET {', '.join(sets)}, updated_by = :sys WHERE uid = :u"),
            params,
        )
        before = {k: _loads(old).get(k) for k in changes}
        await self._log(table, uid, "update", before, changes)
        return True

    async def _log(
        self,
        table: str,
        row_uid: uuid.UUID,
        action: str,
        old: Any,
        new: Any,
        reason: str | None = None,
    ) -> None:
        await self.session.execute(
            text(
                "INSERT INTO config.config_change_log (created_by, table_name, row_uid, action, "
                "old_values, new_values, txn_id, reason) VALUES (:sys, :t, :r, :a, "
                "CAST(:o AS jsonb), CAST(:n AS jsonb), txid_current(), :why)"
            ),
            {
                "sys": self.author,
                "t": table,
                "r": row_uid,
                "a": action,
                "o": json.dumps(old, default=str),
                "n": json.dumps(new, default=str),
                "why": reason,
            },
        )

    # ------------------------------------------------------------------ Step 2 settings
    async def current_version(self, workflow_key: str) -> tuple[uuid.UUID, int] | None:
        """(the current published version's uid, its number), or None."""
        row = (
            await self.session.execute(
                text(
                    "SELECT v.uid, v.version_no FROM config.workflow_current_version cv "
                    "JOIN config.workflow w ON w.uid = cv.workflow_uid "
                    "JOIN config.workflow_version v ON v.uid = cv.workflow_version_uid "
                    "WHERE w.workflow_key = :k"
                ),
                {"k": workflow_key},
            )
        ).first()
        return (row[0], int(row[1])) if row else None

    async def step2_timers(self, version_uid: uuid.UUID) -> dict[str, tuple[uuid.UUID, str]]:
        """name (reach_out, lock_out) -> (action uid, its ``after``) in one version of S02."""
        rows = await self.session.execute(
            text(
                "SELECT a.uid, a.params->>'event', a.params->>'after' "
                "FROM config.workflow_step_action a "
                "JOIN config.workflow_step s ON s.uid = a.workflow_step_uid "
                "WHERE s.workflow_version_uid = :v AND s.code = :code "
                "AND a.action_type = 'schedule_event' AND a.params->>'event' = ANY(:events)"
            ),
            {
                "v": version_uid,
                "code": step2.STEP_CODE,
                "events": list(step2.TIMER_EVENTS.values()),
            },
        )
        by_event = {str(event): (uid, str(after)) for uid, event, after in rows}
        return {
            name: by_event[event] for name, event in step2.TIMER_EVENTS.items() if event in by_event
        }

    async def action_version(self, action_uid: uuid.UUID) -> uuid.UUID | None:
        """The workflow version an action belongs to, or None."""
        row = (
            await self.session.execute(
                text(
                    "SELECT s.workflow_version_uid FROM config.workflow_step_action a "
                    "JOIN config.workflow_step s ON s.uid = a.workflow_step_uid WHERE a.uid = :u"
                ),
                {"u": action_uid},
            )
        ).first()
        return row[0] if row else None

    async def set_timer(self, action_uid: uuid.UUID, after: str) -> bool:
        """Change the ``after`` of one timer action (a draft only: the database refuses the rest).
        Its other params stay as they are. Logged like any edit."""
        row = (
            await self.session.execute(
                text("SELECT params FROM config.workflow_step_action WHERE uid = :u"),
                {"u": action_uid},
            )
        ).scalar_one_or_none()
        if row is None:
            return False
        params = dict(_loads(row))
        if params.get("after") == after:
            return True
        params["after"] = after
        return await self.update("workflow_step_action", action_uid, {"params": params})

    async def parameter(self, key: str) -> dict[str, Any] | None:
        """One setting of the Provider Solutions scope, or None if nobody saved it yet."""
        row = (
            await self.session.execute(
                text(
                    "SELECT uid, value_text, unit, updated_at FROM config.config_parameter "
                    "WHERE param_key = :k AND config_scope = :s"
                ),
                {"k": key, "s": step2.PARAMETER_SCOPE},
            )
        ).first()
        if row is None:
            return None
        return {"uid": row[0], "value": str(row[1]), "unit": row[2], "updated_at": row[3]}

    async def set_parameter(
        self, key: str, value: str, unit: str | None, reason: str | None
    ) -> None:
        """Save a setting. The change log keeps the old value (and the person and the reason)."""
        old = await self.parameter(key)
        if old is None:
            uid = (
                await self.session.execute(
                    text(
                        "INSERT INTO config.config_parameter (created_by, updated_by, param_key, "
                        "config_scope, value_text, unit) VALUES (:sys, :sys, :k, :s, :v, :u) "
                        "RETURNING uid"
                    ),
                    {
                        "sys": self.author,
                        "k": key,
                        "s": step2.PARAMETER_SCOPE,
                        "v": value,
                        "u": unit,
                    },
                )
            ).scalar_one()
            await self._log("config_parameter", uid, "insert", None, {"value": value}, reason)
            return
        await self.session.execute(
            text(
                "UPDATE config.config_parameter SET value_text = :v, unit = :u, updated_by = :sys "
                "WHERE uid = :uid"
            ),
            {"v": value, "u": unit, "sys": self.author, "uid": old["uid"]},
        )
        await self._log(
            "config_parameter",
            old["uid"],
            "update",
            {"value": old["value"]},
            {"value": value},
            reason,
        )

    async def step2_history(self, limit: int = 50) -> list[dict[str, Any]]:
        """The newest changes to the Step 2 settings: the two parameters and the two timers."""
        rows = await self.session.execute(
            text(
                "SELECT l.created_at, l.table_name, l.action, l.old_values, l.new_values, "
                "l.reason, l.created_by, p.param_key FROM config.config_change_log l "
                "LEFT JOIN config.config_parameter p "
                "ON l.table_name = 'config_parameter' AND p.uid = l.row_uid "
                "WHERE (l.table_name = 'config_parameter' AND p.param_key = ANY(:keys)) "
                "OR (l.table_name = 'workflow_step_action' "
                "AND l.new_values->'params'->>'event' = ANY(:events)) "
                "ORDER BY l.created_at DESC, l.uid LIMIT :n"
            ),
            {
                "keys": [step2.LINK_LIFETIME_KEY, step2.SENDER_KEY],
                "events": list(step2.TIMER_EVENTS.values()),
                "n": limit,
            },
        )
        out: list[dict[str, Any]] = []
        for at, table, action, old, new, reason, by, key in rows:
            old, new = _loads(old) or {}, _loads(new) or {}
            if table == "config_parameter":
                setting = key
                before, after = old.get("value"), new.get("value")
            else:
                event = (new.get("params") or {}).get("event")
                setting = next((n for n, e in step2.TIMER_EVENTS.items() if e == event), event)
                before = (old.get("params") or {}).get("after")
                after = (new.get("params") or {}).get("after")
            out.append(
                {
                    "at": at,
                    "setting": setting,
                    "action": action,
                    "old": before,
                    "new": after,
                    "reason": reason,
                    "by": by,
                }
            )
        return out

    # ------------------------------------------------------------------ SLA rules
    async def step_context(self, step_uid: uuid.UUID, lock: bool = False) -> tuple[str, str] | None:
        """(the step's code, the status of its version), or None if there is no such step.
        ``lock``: take the version's row FOR SHARE (for a change; as in ``row_version_status``)."""
        if lock:
            await self._wait_at_most()
        row = (
            await self.session.execute(
                text(
                    "SELECT s.code, v.status FROM config.workflow_step s "
                    "JOIN config.workflow_version v ON v.uid = s.workflow_version_uid "
                    "WHERE s.uid = :s" + (" FOR SHARE OF v" if lock else "")
                ),
                {"s": step_uid},
            )
        ).first()
        return (str(row[0]), str(row[1])) if row else None

    async def milestone_context(
        self, milestone_uid: uuid.UUID, lock: bool = False
    ) -> tuple[uuid.UUID, str] | None:
        """(the version the milestone belongs to, that version's status), or None. ``lock``: also
        take the version's row FOR SHARE (for a change; see ``row_version_status``)."""
        if lock:
            await self._wait_at_most()
        row = (
            await self.session.execute(
                text(
                    "SELECT m.workflow_version_uid, v.status FROM config.milestone m "
                    "JOIN config.workflow_version v ON v.uid = m.workflow_version_uid "
                    "WHERE m.uid = :m" + (" FOR SHARE OF v" if lock else "")
                ),
                {"m": milestone_uid},
            )
        ).first()
        return (row[0], str(row[1])) if row else None

    async def fact_exists(self, version_uid: uuid.UUID, fact_key: str) -> bool:
        found = await self.session.execute(
            text(
                "SELECT 1 FROM config.fact_definition WHERE workflow_version_uid = :v "
                "AND fact_key = :k"
            ),
            {"v": version_uid, "k": fact_key},
        )
        return found.first() is not None

    async def add_milestone(self, version_uid: uuid.UUID, values: dict[str, Any]) -> uuid.UUID:
        """A new milestone in a draft. The function is new when its key is not used yet: then its
        label and position are the ones given, else the function's own are kept."""
        known = (
            await self.session.execute(
                text(
                    "SELECT function_label, function_position FROM config.milestone "
                    "WHERE workflow_version_uid = :v AND function_key = :f LIMIT 1"
                ),
                {"v": version_uid, "f": values["function_key"]},
            )
        ).first()
        if known is not None:
            values = {**values, "function_label": known[0], "function_position": known[1]}
        elif values.get("function_position") is None:
            last = (
                await self.session.execute(
                    text(
                        "SELECT COALESCE(max(function_position), 0) FROM config.milestone "
                        "WHERE workflow_version_uid = :v"
                    ),
                    {"v": version_uid},
                )
            ).scalar_one()
            values = {**values, "function_position": int(last) + 1}
        created = await self.session.execute(
            text(
                "INSERT INTO config.milestone (created_by, updated_by, workflow_version_uid, "
                "function_key, function_label, function_position, position, milestone_key, "
                "label, fact_key) VALUES (:sys, :sys, :v, :function_key, :function_label, "
                ":function_position, :position, :milestone_key, :label, :fact_key) "
                "RETURNING uid"
            ),
            {"sys": self.author, "v": version_uid, **values},
        )
        uid: uuid.UUID = created.scalar_one()
        await self._log("milestone", uid, "insert", None, values)
        return uid

    async def delete_milestone(self, milestone_uid: uuid.UUID) -> bool:
        old = (
            await self.session.execute(
                text("SELECT to_jsonb(t) FROM config.milestone t WHERE uid = :u"),
                {"u": milestone_uid},
            )
        ).scalar_one_or_none()
        if old is None:
            return False
        await self.session.execute(
            text("DELETE FROM config.milestone WHERE uid = :u"), {"u": milestone_uid}
        )
        await self._log("milestone", milestone_uid, "delete", _loads(old), None)
        return True

    async def sla_rules(self, step_uid: uuid.UUID) -> dict[str, dict[str, Any]]:
        """The SLA rules of a step by name, read back from the actions that carry ``rule``."""
        rows = await self.session.execute(
            text(
                "SELECT a.params->>'rule', a.action_type, a.params, "
                "t.template_key, au.audience_key "
                "FROM config.workflow_step_action a "
                "LEFT JOIN config.notification_template t ON t.uid = a.notification_template_uid "
                "LEFT JOIN config.notification_audience au "
                "ON au.uid = a.notification_audience_uid "
                "WHERE a.workflow_step_uid = :s AND a.params ? 'rule' ORDER BY a.position"
            ),
            {"s": step_uid},
        )
        grouped: dict[str, list[dict[str, Any]]] = {}
        for name, kind, params, template, audience in rows:
            grouped.setdefault(name, []).append(
                {
                    "action_type": kind,
                    "params": _loads(params),
                    "template": template,
                    "audience": audience,
                }
            )
        return {name: slarules.read_back(acts) for name, acts in grouped.items()}

    async def sla_rule_problems(self, rule: slarules.SlaRule) -> list[str]:
        """What the rule names that does not exist: a calendar, a template, an audience."""
        wanted: list[tuple[str, str, str]] = []
        for stage in (rule.reminder, rule.expiry):
            if stage is None:
                continue
            if stage.calendar:
                wanted.append(("config.calendar", "calendar_key", stage.calendar))
            resp = stage.respond
            if resp.template:
                wanted.append(("config.notification_template", "template_key", resp.template))
            if resp.audience:
                wanted.append(("config.notification_audience", "audience_key", resp.audience))
        problems: list[str] = []
        for table, column, key in sorted(set(wanted)):
            found = (
                await self.session.execute(
                    text(f"SELECT 1 FROM {table} WHERE {column} = :k"), {"k": key}
                )
            ).first()
            if found is None:
                problems.append(f"no {column.removesuffix('_key').replace('_', ' ')} {key!r}")
        return problems

    async def put_sla_rule(
        self, step_uid: uuid.UUID, step_code: str, name: str, rule: slarules.SlaRule
    ) -> None:
        """Save the rule: its old actions are removed and the new ones added after the step's
        others, and the event types it needs are registered. The caller has checked the names
        (``sla_rule_problems``) and that the version is a draft."""
        before = (await self.sla_rules(step_uid)).get(name)
        await self._remove_rule_actions(step_uid, name)
        position = (
            await self.session.execute(
                text(
                    "SELECT coalesce(max(position), 0) FROM config.workflow_step_action "
                    "WHERE workflow_step_uid = :s"
                ),
                {"s": step_uid},
            )
        ).scalar_one()
        for spec in slarules.expand(step_code, name, rule):
            position += 1
            await self.session.execute(
                text(
                    "INSERT INTO config.workflow_step_action (created_by, updated_by, "
                    "workflow_step_uid, position, fires_when, action_type, "
                    "notification_template_uid, notification_audience_uid, params) "
                    "VALUES (:sys, :sys, :s, :p, :fw, :at, "
                    "(SELECT uid FROM config.notification_template WHERE template_key = :t), "
                    "(SELECT uid FROM config.notification_audience WHERE audience_key = :a), "
                    "CAST(:params AS jsonb))"
                ),
                {
                    "sys": self.author,
                    "s": step_uid,
                    "p": position,
                    "fw": spec["fires_when"],
                    "at": spec["action_type"],
                    "t": spec["template"],
                    "a": spec["audience"],
                    "params": json.dumps(spec["params"]),
                },
            )
        # NOTE: event_definition is shared by every version (it is not part of a draft). These rows
        # are written NOW, while the draft is edited, and stay if the draft is never published; an
        # event type another version already uses gets its description overwritten. The row is the
        # name and description of an event the rule will emit: it carries no behaviour by itself.
        for event_type, description in slarules.events(step_code, name, rule):
            await self.session.execute(
                text(
                    "INSERT INTO config.event_definition (created_by, updated_by, event_type, "
                    "source_system, topic, correlation_path, status_path, statuses, description) "
                    "VALUES (:sys, :sys, :e, 'workflow', NULL, '$.onboarding_id', NULL, "
                    "CAST(NULL AS text[]), :d) "
                    "ON CONFLICT (event_type) DO UPDATE SET description = EXCLUDED.description, "
                    "updated_by = EXCLUDED.updated_by"
                ),
                {"sys": self.author, "e": event_type, "d": description},
            )
        await self._log(
            "workflow_step_action",
            step_uid,
            "update" if before else "insert",
            {name: before},
            {name: rule.model_dump()},
        )

    async def delete_sla_rule(self, step_uid: uuid.UUID, name: str) -> bool:
        """Remove the rule's actions. False if the step has no such rule. The event types stay
        registered: an event may already be scheduled, and it is harmless."""
        before = (await self.sla_rules(step_uid)).get(name)
        if before is None:
            return False
        await self._remove_rule_actions(step_uid, name)
        await self._log("workflow_step_action", step_uid, "delete", {name: before}, None)
        return True

    async def _remove_rule_actions(self, step_uid: uuid.UUID, name: str) -> None:
        await self.session.execute(
            text(
                "DELETE FROM config.workflow_step_action "
                "WHERE workflow_step_uid = :s AND params->>'rule' = :n"
            ),
            {"s": step_uid, "n": name},
        )

    # ------------------------------------------------------------------ task clocks
    async def _task_action(self, step_uid: uuid.UUID, position: int) -> dict[str, Any] | None:
        found = (
            await self.session.execute(
                text(
                    "SELECT action_type, fires_when, params FROM config.workflow_step_action "
                    "WHERE workflow_step_uid = :s AND position = :p"
                ),
                {"s": step_uid, "p": position},
            )
        ).first()
        if found is None:
            return None
        return {"action_type": found[0], "fires_when": found[1], "params": _loads(found[2])}

    async def task_clocks(self, step_uid: uuid.UUID) -> dict[str, dict[str, Any]]:
        """The task clocks of a step by name, read back from the actions they made."""
        rows = (
            await self.session.execute(
                text(
                    "SELECT position, action_type, params FROM config.workflow_step_action "
                    "WHERE workflow_step_uid = :s AND (params ? 'clock_root' OR params ? 'clock') "
                    "ORDER BY position"
                ),
                {"s": step_uid},
            )
        ).all()
        made: dict[str, list[dict[str, Any]]] = {}
        on_task: dict[str, int] = {}
        for position, kind, params in rows:
            params = _loads(params)
            if "clock_root" in params:
                made.setdefault(params["clock_root"], []).append(
                    {"action_type": kind, "params": params}
                )
            elif kind == "create_task":
                on_task[params["clock"]] = position
        return {
            root: taskclocks.read_back(acts, on_task[root])
            for root, acts in made.items()
            if root in on_task
        }

    async def task_clock_problems(
        self, step_uid: uuid.UUID, clock: taskclocks.TaskClock, name: str | None = None
    ) -> list[str]:
        """What the clock names that does not exist or cannot take a clock: the task action, a
        calendar."""
        problems: list[str] = []
        task = await self._task_action(step_uid, clock.task_position)
        if task is None or task["action_type"] != "create_task":
            problems.append(f"action {clock.task_position} of the step is not a create_task action")
        elif "clock_root" in task["params"]:
            problems.append("a clock cannot be put on a task that a clock made")
        elif task["fires_when"] == "on_event" and task["params"].get("when") is None:
            problems.append("the task is on_event but has no 'when': a clock needs a start")
        if name is not None:
            # a chain's levels are <name>, <name>_l1 ...: no other clock may use one of those names
            for other in await self.task_clocks(step_uid):
                if other != name and (
                    re.fullmatch(re.escape(name) + r"_l\d+", other)
                    or re.fullmatch(re.escape(other) + r"_l\d+", name)
                ):
                    problems.append(f"the clock name {name!r} collides with the clock {other!r}")
        calendars: set[str] = set()
        node: Any = clock
        while node is not None:
            if node.calendar:
                calendars.add(node.calendar)
            nxt = node.escalation.clock
            node = nxt
        for key in sorted(calendars):
            found = (
                await self.session.execute(
                    text("SELECT 1 FROM config.calendar WHERE calendar_key = :k"), {"k": key}
                )
            ).first()
            if found is None:
                problems.append(f"no calendar {key!r}")
        return problems

    async def put_task_clock(
        self, step_uid: uuid.UUID, step_code: str, root: str, clock: taskclocks.TaskClock
    ) -> None:
        """Save the clock: the task gets its ``clock`` name, the escalation actions are added after
        the step's others (the old ones of this clock are removed first), and the event types are
        registered. The caller has checked ``task_clock_problems`` and that the version is a
        draft."""
        before = (await self.task_clocks(step_uid)).get(root)
        await self._remove_clock_actions(step_uid, root)
        task = await self._task_action(step_uid, clock.task_position)
        assert task is not None  # checked by the caller
        spec = taskclocks.expand(step_code, root, clock, task)
        await self.session.execute(
            text(
                "UPDATE config.workflow_step_action SET params = params || CAST(:p AS jsonb), "
                "updated_by = :sys WHERE workflow_step_uid = :s AND position = :pos"
            ),
            {
                "p": json.dumps(spec["task_params"]),
                "sys": self.author,
                "s": step_uid,
                "pos": clock.task_position,
            },
        )
        position = (
            await self.session.execute(
                text(
                    "SELECT coalesce(max(position), 0) FROM config.workflow_step_action "
                    "WHERE workflow_step_uid = :s"
                ),
                {"s": step_uid},
            )
        ).scalar_one()
        for action in spec["actions"]:
            position += 1
            await self.session.execute(
                text(
                    "INSERT INTO config.workflow_step_action (created_by, updated_by, "
                    "workflow_step_uid, position, fires_when, action_type, params) "
                    "VALUES (:sys, :sys, :s, :p, :fw, :at, CAST(:params AS jsonb))"
                ),
                {
                    "sys": self.author,
                    "s": step_uid,
                    "p": position,
                    "fw": action["fires_when"],
                    "at": action["action_type"],
                    "params": json.dumps(action["params"]),
                },
            )
        for event_type, description in taskclocks.events(step_code, root, clock):
            await self.session.execute(
                text(
                    "INSERT INTO config.event_definition (created_by, updated_by, event_type, "
                    "source_system, topic, correlation_path, status_path, statuses, description) "
                    "VALUES (:sys, :sys, :e, 'workflow', NULL, '$.onboarding_id', NULL, "
                    "CAST(NULL AS text[]), :d) "
                    "ON CONFLICT (event_type) DO UPDATE SET description = EXCLUDED.description, "
                    "updated_by = EXCLUDED.updated_by"
                ),
                {"sys": self.author, "e": event_type, "d": description},
            )
        await self._log(
            "workflow_step_action",
            step_uid,
            "update" if before else "insert",
            {root: before},
            {root: clock.model_dump()},
        )

    async def delete_task_clock(self, step_uid: uuid.UUID, root: str) -> bool:
        """Remove the clock: its actions go and the task loses its ``clock``. False if the step has
        no such clock. The event types stay registered (one may already be scheduled)."""
        before = (await self.task_clocks(step_uid)).get(root)
        if before is None:
            return False
        await self._remove_clock_actions(step_uid, root)
        await self._log("workflow_step_action", step_uid, "delete", {root: before}, None)
        return True

    async def _remove_clock_actions(self, step_uid: uuid.UUID, root: str) -> None:
        await self.session.execute(
            text(
                "DELETE FROM config.workflow_step_action "
                "WHERE workflow_step_uid = :s AND params->>'clock_root' = :n"
            ),
            {"s": step_uid, "n": root},
        )
        await self.session.execute(
            text(
                "UPDATE config.workflow_step_action SET params = params - 'clock', "
                "updated_by = :sys WHERE workflow_step_uid = :s AND params->>'clock' = :n "
                "AND NOT (params ? 'clock_root')"
            ),
            {"s": step_uid, "n": root, "sys": self.author},
        )

    # ------------------------------------------------------------------ approve, publish
    async def snapshot(self, version_uid: uuid.UUID) -> dict[str, Any]:
        raw = (await self.session.execute(text(SNAPSHOT_SQL), {"v": version_uid})).scalar_one()
        snapshot: dict[str, Any] = _loads(raw)
        return snapshot

    async def creator_of(self, version_uid: uuid.UUID) -> str | None:
        """The person who made the draft (``created_by`` of the version), or None."""
        row = (
            await self.session.execute(
                text("SELECT created_by FROM config.workflow_version WHERE uid = :v"),
                {"v": version_uid},
            )
        ).first()
        return str(row[0]) if row and row[0] is not None else None

    async def has_edited(self, version_uid: uuid.UUID, person: str) -> bool:
        """Whether this person changed anything in the draft: a step, dependency, action, fact,
        milestone or SLA rule (the change log names who made each change; the audit columns of the
        rows name who touched them last). The database refuses an approval by the draft's creator
        only; the two-person rule needs the editors too, or one person could edit the whole draft
        and approve it."""
        row = (
            await self.session.execute(
                text(_EDITED_BY),
                {"v": version_uid, "vt": str(version_uid), "p": person},
            )
        ).first()
        return row is not None

    async def approve(self, version_uid: uuid.UUID) -> bool:
        """Draft -> approved. False, and nothing logged, if the version is no longer a draft."""
        result = await self.session.execute(
            text(
                "UPDATE config.workflow_version SET status = 'approved', approved_by = :a, "
                "approved_at = now(), updated_by = :sys WHERE uid = :v AND status = 'draft'"
            ),
            {"a": self.approver, "sys": self.author, "v": version_uid},
        )
        if getattr(result, "rowcount", 0) != 1:
            return False
        await self._log(
            "workflow_version", version_uid, "approve", {"status": "draft"}, {"status": "approved"}
        )
        return True

    async def publish(self, version_uid: uuid.UUID, snapshot: dict[str, Any]) -> bool:
        """Approved -> published and current. False (nothing else written) when the version was
        not approved any more."""
        result = await self.session.execute(
            text(
                "UPDATE config.workflow_version SET definition_snapshot = CAST(:j AS jsonb), "
                "snapshot_sha256 = sha256(convert_to(CAST(:j AS jsonb)::text, 'UTF8')), "
                "status = 'published', published_at = now(), updated_by = :sys "
                "WHERE uid = :v AND status = 'approved'"
            ),
            {"j": json.dumps(snapshot), "sys": self.author, "v": version_uid},
        )
        if getattr(result, "rowcount", 0) != 1:
            return False
        await self.session.execute(
            text(
                "INSERT INTO config.workflow_current_version (created_by, updated_by, "
                "workflow_uid, workflow_version_uid) SELECT :sys, :sys, workflow_uid, uid "
                "FROM config.workflow_version WHERE uid = :v "
                "ON CONFLICT (workflow_uid) DO UPDATE SET "
                "workflow_version_uid = EXCLUDED.workflow_version_uid, "
                "updated_by = EXCLUDED.updated_by"
            ),
            {"sys": self.author, "v": version_uid},
        )
        await self._log(
            "workflow_version",
            version_uid,
            "publish",
            {"status": "approved"},
            {"status": "published"},
        )
        return True


# Did person :p change this version (:v, and :vt as text)? The rows of the version, whoever last
# touched them or made them; or a logged change (insert / update / delete) of one of its rows, a
# milestone that was deleted (its old values name the version), or an SLA rule of one of its steps.
_EDITED_BY = """
SELECT 1 WHERE
  EXISTS (SELECT 1 FROM config.workflow_step s WHERE s.workflow_version_uid = :v
          AND CAST(:p AS uuid) IN (s.created_by, s.updated_by))
  OR EXISTS (SELECT 1 FROM config.dependency d JOIN config.workflow_step s
             ON s.uid = d.workflow_step_uid WHERE s.workflow_version_uid = :v
             AND CAST(:p AS uuid) IN (d.created_by, d.updated_by))
  OR EXISTS (SELECT 1 FROM config.workflow_step_action a JOIN config.workflow_step s
             ON s.uid = a.workflow_step_uid WHERE s.workflow_version_uid = :v
             AND CAST(:p AS uuid) IN (a.created_by, a.updated_by))
  OR EXISTS (SELECT 1 FROM config.fact_definition f WHERE f.workflow_version_uid = :v
             AND CAST(:p AS uuid) IN (f.created_by, f.updated_by))
  OR EXISTS (SELECT 1 FROM config.milestone m WHERE m.workflow_version_uid = :v
             AND CAST(:p AS uuid) IN (m.created_by, m.updated_by))
  OR EXISTS (
    SELECT 1 FROM config.config_change_log l
    WHERE l.created_by = CAST(:p AS uuid) AND l.action IN ('insert', 'update', 'delete')
    AND (
      l.row_uid IN (SELECT uid FROM config.workflow_step WHERE workflow_version_uid = :v)
      OR l.row_uid IN (SELECT d.uid FROM config.dependency d JOIN config.workflow_step s
                       ON s.uid = d.workflow_step_uid WHERE s.workflow_version_uid = :v)
      OR l.row_uid IN (SELECT a.uid FROM config.workflow_step_action a JOIN config.workflow_step s
                       ON s.uid = a.workflow_step_uid WHERE s.workflow_version_uid = :v)
      OR l.row_uid IN (SELECT uid FROM config.fact_definition WHERE workflow_version_uid = :v)
      OR l.row_uid IN (SELECT uid FROM config.milestone WHERE workflow_version_uid = :v)
      OR l.old_values ->> 'workflow_version_uid' = :vt
    )
  )
"""

# The status of the version an editable row belongs to (parameter :u is the row's uid).
_VERSION_OF_ROW: dict[str, str] = {
    "workflow_step": (
        "SELECT v.status FROM config.workflow_step s JOIN config.workflow_version v "
        "ON v.uid = s.workflow_version_uid WHERE s.uid = :u"
    ),
    "dependency": (
        "SELECT v.status FROM config.dependency d JOIN config.workflow_step s "
        "ON s.uid = d.workflow_step_uid JOIN config.workflow_version v "
        "ON v.uid = s.workflow_version_uid WHERE d.uid = :u"
    ),
    "workflow_step_action": (
        "SELECT v.status FROM config.workflow_step_action a JOIN config.workflow_step s "
        "ON s.uid = a.workflow_step_uid JOIN config.workflow_version v "
        "ON v.uid = s.workflow_version_uid WHERE a.uid = :u"
    ),
    "fact_definition": (
        "SELECT v.status FROM config.fact_definition f JOIN config.workflow_version v "
        "ON v.uid = f.workflow_version_uid WHERE f.uid = :u"
    ),
}

# the jsonb columns of the tables that are cloned (they must be sent as JSON text)
_JSONB: dict[str, tuple[str, ...]] = {
    "workflow_version": ("definition_snapshot",),
    "workflow_step": ("done_when", "documents"),
    "dependency": ("condition",),
    "workflow_step_action": ("params",),
    "fact_definition": ("expression",),
}
