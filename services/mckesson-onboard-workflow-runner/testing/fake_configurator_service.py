"""A stand-in for the configurator-service in the integration tests.

The runner reads the workflow definition and the catalogues through the configurator-service's read
API (``app.config_client``). The integration tests have a database and no configurator-service, so
this class answers the same questions with the same queries the service runs, on the connection the
test uses (so a test sees the config rows it inserted, and rolls them back with everything else).
It has no cache: the real client's caches are tested in ``tests/test_config_client.py``, and the
service's own behaviour in its own project.
"""

from __future__ import annotations

import json
import uuid
from collections.abc import Iterable, Sequence
from typing import Any

from mckesson_db.departments import DEPARTMENTS, department_of
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection

from app.config_client import (
    CaseViewField,
    CaseViewTemplate,
    CustomerType,
    DataFieldInfo,
    EventDefinition,
    MilestoneInfo,
    OperationPolicy,
    PrerequisiteAction,
    SlaMilestoneInfo,
    Snapshot,
    StepInfo,
    TaskTypeInfo,
    VersionInfo,
)

SLA_DEPARTMENTS = tuple(d for d in DEPARTMENTS if d != "onboarding")


def _dict(value: Any) -> dict[str, Any]:
    parsed = json.loads(value) if isinstance(value, str) else value
    return parsed if isinstance(parsed, dict) else {}


class FakeConfiguratorService:
    def __init__(self, conn: AsyncConnection) -> None:
        self._conn = conn
        self.calls: list[str] = []  # the operations asked, in order

    async def _rows(self, sql: str, **params: Any) -> list[Any]:
        return list((await self._conn.execute(text(sql), params)).all())

    # ---- events
    async def _definitions(self, where: str, **params: Any) -> list[EventDefinition]:
        definitions = await self._rows(
            "SELECT uid, event_type, source_system, statuses, description, dedupe_rule "
            f"FROM config.event_definition {where} ORDER BY event_type",
            **params,
        )
        actions = await self._rows(
            "SELECT event_definition_uid, position, action_type, params "
            "FROM config.event_prerequisite_action WHERE enabled "
            "AND status IN ('approved', 'published') ORDER BY event_definition_uid, position"
        )
        by_event: dict[uuid.UUID, list[PrerequisiteAction]] = {}
        for uid, position, action_type, params_ in actions:
            by_event.setdefault(uid, []).append(
                PrerequisiteAction(position, action_type, _dict(params_))
            )
        return [
            EventDefinition(
                d[0],
                d[1],
                d[2],
                list(d[3]) if d[3] else None,
                d[4],
                tuple(by_event.get(d[0], [])),
                _dict(d[5]) or None,
            )
            for d in definitions
        ]

    async def event_definition(self, event_type: str) -> EventDefinition | None:
        self.calls.append("event_definition")
        found = await self._definitions("WHERE event_type = :t", t=event_type)
        return found[0] if found else None

    async def event_definition_by_uid(self, uid: uuid.UUID) -> EventDefinition | None:
        self.calls.append("event_definition_by_uid")
        found = await self._definitions("WHERE uid = :u", u=uid)
        return found[0] if found else None

    async def event_definitions(self) -> list[EventDefinition]:
        self.calls.append("event_definitions")
        return await self._definitions("")

    async def restart_rules(self) -> list[tuple[str, list[str]]]:
        self.calls.append("restart_rules")
        rows = await self._rows(
            "SELECT d.event_type, a.params FROM config.event_prerequisite_action a "
            "JOIN config.event_definition d ON d.uid = a.event_definition_uid "
            "WHERE a.action_type = 'restart_step' AND a.enabled AND a.status = 'approved'"
        )
        return [(r[0], list(_dict(r[1]).get("forget_events") or [])) for r in rows]

    # ---- customer types and versions
    async def customer_type_uid(self, key: str) -> uuid.UUID | None:
        return (
            await self._conn.execute(
                text("SELECT uid FROM config.customer_type WHERE customer_type_key = :k"),
                {"k": key},
            )
        ).scalar_one_or_none()

    async def customer_types(self, uids: Iterable[uuid.UUID]) -> dict[uuid.UUID, CustomerType]:
        rows = await self._rows(
            "SELECT uid, customer_type_key FROM config.customer_type WHERE uid = ANY(:u)",
            u=list(uids),
        )
        return {r[0]: CustomerType(r[0], r[1]) for r in rows}

    async def customer_type_keys(self) -> list[str]:
        return [
            r[0]
            for r in await self._rows(
                "SELECT customer_type_key FROM config.customer_type ORDER BY 1"
            )
        ]

    async def current_version_uid(
        self, customer_type_uid: uuid.UUID, *, for_child: bool = False
    ) -> uuid.UUID | None:
        self.calls.append("current_version_uid")
        return (
            await self._conn.execute(
                text(
                    "SELECT cv.workflow_version_uid FROM config.workflow_for_customer_type a "
                    "JOIN config.workflow_current_version cv ON cv.workflow_uid = a.workflow_uid "
                    "JOIN config.workflow_version v ON v.uid = cv.workflow_version_uid "
                    "WHERE a.status IN ('approved', 'published') AND v.status = 'published' "
                    "AND a.for_child = :child "
                    "AND (a.customer_type_uid = :ct OR a.customer_type_uid IS NULL) "
                    "AND a.valid_from <= now() AND (a.valid_to IS NULL OR a.valid_to > now()) "
                    "ORDER BY (a.customer_type_uid IS NULL), a.valid_from DESC LIMIT 1"
                ),
                {"ct": customer_type_uid, "child": for_child},
            )
        ).scalar_one_or_none()

    async def versions(self, uids: Iterable[uuid.UUID]) -> dict[uuid.UUID, VersionInfo]:
        rows = await self._rows(
            "SELECT v.uid, w.workflow_key, v.version_no, v.status, w.config_scope "
            "FROM config.workflow_version v JOIN config.workflow w ON w.uid = v.workflow_uid "
            "WHERE v.uid = ANY(:u)",
            u=list(uids),
        )
        return {r[0]: VersionInfo(*r) for r in rows}

    async def snapshot(self, version_uid: uuid.UUID) -> Snapshot | None:
        self.calls.append("snapshot")
        row = await self._rows(
            "SELECT v.uid, v.status, encode(v.snapshot_sha256, 'hex'), "
            "v.snapshot_sha256 = sha256(convert_to(v.definition_snapshot::text, 'UTF8')), "
            "v.definition_snapshot FROM config.workflow_version v "
            "WHERE v.uid = :u AND v.definition_snapshot IS NOT NULL",
            u=version_uid,
        )
        if not row:
            return None
        r = row[0]
        return Snapshot(r[0], r[1], r[2], bool(r[3]), _dict(r[4]))

    async def steps_of_version(self, version_uid: uuid.UUID) -> list[StepInfo]:
        rows = await self._rows(
            "SELECT uid, code, step_key, name, scope FROM config.workflow_step "
            "WHERE workflow_version_uid = :v ORDER BY code",
            v=version_uid,
        )
        return [StepInfo(*r) for r in rows]

    async def steps(self, uids: Iterable[uuid.UUID]) -> dict[uuid.UUID, StepInfo]:
        rows = await self._rows(
            "SELECT uid, code, step_key, name, scope FROM config.workflow_step WHERE uid = ANY(:u)",
            u=list(uids),
        )
        return {r[0]: StepInfo(*r) for r in rows}

    async def milestones_of_version(self, version_uid: uuid.UUID) -> list[MilestoneInfo]:
        rows = await self._rows(
            "SELECT function_key, function_label, milestone_key, label, fact_key "
            "FROM config.milestone WHERE workflow_version_uid = :v "
            "ORDER BY function_position, position",
            v=version_uid,
        )
        return [MilestoneInfo(*r) for r in rows]

    # ---- parameters and reference data
    async def parameter(self, key: str, version_uid: uuid.UUID | None) -> str | None:
        found = (
            await self._conn.execute(
                text(
                    "SELECT p.value_text FROM config.workflow_version v "
                    "JOIN config.workflow w ON w.uid = v.workflow_uid "
                    "JOIN config.config_parameter p ON p.param_key = :k "
                    "AND p.config_scope IN (w.config_scope, 'foundation') "
                    "WHERE v.uid = :v ORDER BY (p.config_scope = 'foundation') LIMIT 1"
                ),
                {"k": key, "v": version_uid},
            )
        ).scalar_one_or_none()
        if found is None and version_uid is None:
            found = (
                await self._conn.execute(
                    text(
                        "SELECT value_text FROM config.config_parameter "
                        "WHERE param_key = :k AND config_scope = 'foundation'"
                    ),
                    {"k": key},
                )
            ).scalar_one_or_none()
        return found

    async def data_fields_by_key(self, keys: Sequence[str]) -> dict[str, DataFieldInfo]:
        rows = await self._rows(
            "SELECT uid, field_key, label, data_type, is_pii FROM config.data_field "
            "WHERE field_key = ANY(:k)",
            k=list(keys),
        )
        return {r[1]: DataFieldInfo(r[0], r[1], r[2], r[3], bool(r[4])) for r in rows}

    async def data_fields_by_uid(self, uids: Iterable[uuid.UUID]) -> dict[uuid.UUID, DataFieldInfo]:
        rows = await self._rows(
            "SELECT uid, field_key, label, data_type, is_pii FROM config.data_field "
            "WHERE uid = ANY(:u)",
            u=list(uids),
        )
        return {r[0]: DataFieldInfo(r[0], r[1], r[2], r[3], bool(r[4])) for r in rows}

    async def _uid(self, sql: str, **params: Any) -> uuid.UUID | None:
        return (await self._conn.execute(text(sql), params)).scalar_one_or_none()

    async def reason_code_uid(self, scope: str, code_key: str) -> uuid.UUID | None:
        return await self._uid(
            "SELECT uid FROM config.reason_code WHERE scope = :s AND code_key = :k",
            s=scope,
            k=code_key,
        )

    async def document_type_uid(self, key: str) -> uuid.UUID | None:
        return await self._uid("SELECT uid FROM config.document_type WHERE type_key = :k", k=key)

    async def document_type_names(self, keys: Sequence[str]) -> dict[str, str]:
        rows = await self._rows(
            "SELECT type_key, name FROM config.document_type WHERE type_key = ANY(:k)",
            k=list(keys),
        )
        return {r[0]: r[1] for r in rows}

    async def sla_milestones_by_key(self, key: str) -> SlaMilestoneInfo | None:
        rows = await self._rows(
            "SELECT m.uid, m.milestone_key, ck.clock_key FROM config.sla_milestone m "
            "JOIN config.sla_clock ck ON ck.uid = m.clock_uid WHERE m.milestone_key = :k",
            k=key,
        )
        return SlaMilestoneInfo(*rows[0]) if rows else None

    async def sla_milestones_by_uid(
        self, uids: Iterable[uuid.UUID]
    ) -> dict[uuid.UUID, SlaMilestoneInfo]:
        rows = await self._rows(
            "SELECT m.uid, m.milestone_key, ck.clock_key FROM config.sla_milestone m "
            "JOIN config.sla_clock ck ON ck.uid = m.clock_uid WHERE m.uid = ANY(:u)",
            u=list(uids),
        )
        return {r[0]: SlaMilestoneInfo(*r) for r in rows}

    async def adapter_operation_uid(self, adapter_key: str, operation_key: str) -> uuid.UUID | None:
        return await self._uid(
            "SELECT o.uid FROM config.adapter_operation o JOIN config.adapter a "
            "ON a.uid = o.adapter_uid WHERE a.adapter_key = :a AND o.operation_key = :o",
            a=adapter_key,
            o=operation_key,
        )

    async def adapter_operation_policy(self, operation_key: str) -> OperationPolicy:
        adapter, _, operation = operation_key.partition(".")
        rows = await self._rows(
            "SELECT o.idempotent, EXTRACT(EPOCH FROM o.default_timeout) "
            "FROM config.adapter_operation o JOIN config.adapter a ON a.uid = o.adapter_uid "
            "WHERE a.adapter_key = :a AND o.operation_key = :o",
            a=adapter,
            o=operation,
        )
        if not rows:
            return OperationPolicy()
        seconds = float(rows[0][1]) if rows[0][1] is not None and float(rows[0][1]) > 0 else None
        return OperationPolicy(idempotent=bool(rows[0][0]), timeout_seconds=seconds)

    async def case_view_templates(self, roles: Sequence[str]) -> list[CaseViewTemplate]:
        self.calls.append("case_view_templates")
        codes = await self._rows(
            "SELECT template_code FROM config.case_view_role "
            "WHERE role = ANY(CAST(:r AS text[])) ORDER BY role",
            r=sorted(roles),
        )
        found: list[CaseViewTemplate] = []
        for code in dict.fromkeys(str(c[0]) for c in codes):
            head = await self._rows(
                "SELECT uid, version_no, name, department, header_fields "
                "FROM config.case_view_template WHERE code = :c AND status = 'published'",
                c=code,
            )
            if not head:
                continue
            fields = await self._rows(
                "SELECT d.field_key, d.label, d.data_type, "
                "(d.sensitivity IN ('public', 'internal') AND NOT d.is_pii) "
                "FROM config.case_view_field f JOIN config.data_field d "
                "ON d.uid = f.data_field_uid WHERE f.template_uid = :t ORDER BY f.position",
                t=head[0][0],
            )
            header = head[0][4] if isinstance(head[0][4], list) else json.loads(head[0][4])
            found.append(
                CaseViewTemplate(
                    code,
                    int(head[0][1]),
                    str(head[0][2]),
                    head[0][3],
                    list(header),
                    [CaseViewField(str(f[0]), str(f[1]), str(f[2]), bool(f[3])) for f in fields],
                )
            )
        return found

    async def task_types(self) -> list[TaskTypeInfo]:
        self.calls.append("task_types")
        rows = await self._rows(
            "SELECT code, name, department, match_title, assign_within_minutes, "
            "repeat_every_minutes, business_hours_only, enabled FROM config.task_type "
            "ORDER BY department, code"
        )
        return [TaskTypeInfo(*r) for r in rows]

    async def task_type_code(self, role: str, title: str) -> str | None:
        self.calls.append("task_type_code")
        department = department_of(role)
        if department not in SLA_DEPARTMENTS:
            return None
        rows = await self._rows(
            "SELECT code FROM config.task_type WHERE enabled AND department = :d "
            "AND (match_title IS NULL OR :t LIKE match_title) "
            "ORDER BY length(coalesce(match_title, '')) DESC, code LIMIT 1",
            d=department,
            t=title,
        )
        return str(rows[0][0]) if rows else None

    async def calendar(self, key: str) -> dict[str, Any] | None:
        self.calls.append("calendar")
        rows = await self._rows(
            "SELECT jsonb_build_object('calendar', cal.calendar_key, "
            "'time_zone', cal.time_zone, 'working_periods', "
            "(SELECT coalesce(jsonb_agg(jsonb_build_object('weekday', wp.weekday, "
            "'opens', wp.opens::text, 'closes', wp.closes::text) "
            "ORDER BY wp.weekday, wp.opens), '[]'::jsonb) "
            "FROM config.calendar_working_period wp WHERE wp.calendar_uid = cal.uid), "
            "'holidays', (SELECT coalesce(jsonb_agg(jsonb_build_object('date', "
            "h.holiday_date, 'opens', h.opens::text, 'closes', h.closes::text, "
            "'name', h.name) ORDER BY h.holiday_date), '[]'::jsonb) "
            "FROM config.calendar_holiday h WHERE h.calendar_uid = cal.uid)) "
            "FROM config.calendar cal WHERE cal.calendar_key = :k",
            k=key,
        )
        if not rows:
            return None
        raw = rows[0][0]
        return raw if isinstance(raw, dict) else json.loads(raw)

    async def notification_template_uid(self, key: str) -> uuid.UUID | None:
        return await self._uid(
            "SELECT uid FROM config.notification_template WHERE template_key = :k", k=key
        )

    async def notification_audience_uid(self, key: str) -> uuid.UUID | None:
        return await self._uid(
            "SELECT uid FROM config.notification_audience WHERE audience_key = :k", k=key
        )
