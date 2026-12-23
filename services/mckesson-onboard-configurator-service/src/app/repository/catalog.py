"""The read side the workflow runner uses: small, flat lookups of the ``config`` tables.

Nothing here writes. Each method answers one question the runner used to ask of the ``config``
schema with SQL (see API_INVENTORY.md): a row by key or by uid, or a batch of them, so that the
runner can replace a JOIN between its own ``runtime`` tables and ``config`` with two calls.
"""

from __future__ import annotations

import json
import uuid
from collections.abc import Sequence
from typing import Any

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

# the most ids or keys one call may carry
BATCH_LIMIT = 200


def _json(value: Any) -> Any:
    return json.loads(value) if isinstance(value, str) else value


class CatalogRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def _rows(self, sql: str, **params: Any) -> list[dict[str, Any]]:
        result = await self.session.execute(text(sql), params)
        return [dict(r) for r in result.mappings()]

    # ------------------------------------------------------------ workflow versions
    _VERSION = (
        "SELECT v.uid, v.workflow_uid, w.workflow_key, w.name AS workflow_name, "
        "w.config_scope, v.version_no, v.status, v.published_at, "
        "(v.definition_snapshot IS NOT NULL) AS has_snapshot, "
        "encode(v.snapshot_sha256, 'hex') AS snapshot_sha256 "
        "FROM config.workflow_version v JOIN config.workflow w ON w.uid = v.workflow_uid "
    )

    async def versions(self, uids: Sequence[uuid.UUID]) -> list[dict[str, Any]]:
        return await self._rows(
            f"{self._VERSION}WHERE v.uid = ANY(:u) ORDER BY v.uid", u=list(uids)
        )

    async def snapshot(self, version_uid: uuid.UUID) -> dict[str, Any] | None:
        """The pinned definition of a version and whether it still matches its stored hash."""
        rows = await self._rows(
            "SELECT v.uid AS version_uid, v.status, encode(v.snapshot_sha256, 'hex') AS sha256, "
            "(v.snapshot_sha256 = sha256(convert_to(v.definition_snapshot::text, 'UTF8'))) "
            "AS hash_matches, v.definition_snapshot AS snapshot "
            "FROM config.workflow_version v "
            "WHERE v.uid = :u AND v.definition_snapshot IS NOT NULL",
            u=version_uid,
        )
        if not rows:
            return None
        row = rows[0]
        row["snapshot"] = _json(row["snapshot"])
        row["hash_matches"] = bool(row["hash_matches"])
        return row

    async def steps_of_version(self, version_uid: uuid.UUID) -> list[dict[str, Any]]:
        return await self._rows(
            f"{self._STEP} WHERE s.workflow_version_uid = :v ORDER BY s.position, s.code",
            v=version_uid,
        )

    _STEP = (
        "SELECT s.uid, s.workflow_version_uid, s.code, s.step_key, s.name, s.scope, s.who, "
        "s.group_label, s.position, s.enabled, s.description "
        "FROM config.workflow_step s"
    )

    async def steps(self, uids: Sequence[uuid.UUID]) -> list[dict[str, Any]]:
        return await self._rows(f"{self._STEP} WHERE s.uid = ANY(:u) ORDER BY s.code", u=list(uids))

    async def milestones_of_version(self, version_uid: uuid.UUID) -> list[dict[str, Any]]:
        return await self._rows(
            "SELECT m.uid, m.function_key, m.function_label, m.function_position, m.position, "
            "m.milestone_key, m.label, m.fact_key FROM config.milestone m "
            "WHERE m.workflow_version_uid = :v "
            "ORDER BY m.function_position, m.position, m.milestone_key",
            v=version_uid,
        )

    # ------------------------------------------------------------ customer types
    async def customer_types(
        self, keys: Sequence[str] | None = None, uids: Sequence[uuid.UUID] | None = None
    ) -> list[dict[str, Any]]:
        where = []
        params: dict[str, Any] = {}
        if keys is not None:
            where.append("customer_type_key = ANY(:k)")
            params["k"] = list(keys)
        if uids is not None:
            where.append("uid = ANY(:u)")
            params["u"] = list(uids)
        clause = f" WHERE {' AND '.join(where)}" if where else ""
        return await self._rows(
            "SELECT uid, customer_type_key AS key, name, description "
            f"FROM config.customer_type{clause} ORDER BY customer_type_key",
            **params,
        )

    async def current_version(
        self, customer_type_uid: uuid.UUID, *, for_child: bool
    ) -> uuid.UUID | None:
        """The published version a new onboarding of this customer type starts on.

        The assignment for the type itself wins over the default (no customer type); only an
        approved or published assignment that is valid now counts, and only a published version.
        ``for_child`` picks the assignments for child onboardings.
        """
        rows = await self._rows(
            "SELECT cv.workflow_version_uid AS uid FROM config.workflow_for_customer_type a "
            "JOIN config.workflow_current_version cv ON cv.workflow_uid = a.workflow_uid "
            "JOIN config.workflow_version v ON v.uid = cv.workflow_version_uid "
            "WHERE a.status IN ('approved', 'published') AND v.status = 'published' "
            "AND a.for_child = :child "
            "AND (a.customer_type_uid = :ct OR a.customer_type_uid IS NULL) "
            "AND a.valid_from <= now() AND (a.valid_to IS NULL OR a.valid_to > now()) "
            "ORDER BY (a.customer_type_uid IS NULL), a.valid_from DESC LIMIT 1",
            ct=customer_type_uid,
            child=for_child,
        )
        return rows[0]["uid"] if rows else None

    # ------------------------------------------------------------ events
    async def event_definitions(
        self,
        event_types: Sequence[str] | None = None,
        uids: Sequence[uuid.UUID] | None = None,
    ) -> list[dict[str, Any]]:
        """Event definitions with the prerequisite actions that are on (enabled, approved or
        published), in order."""
        where = []
        params: dict[str, Any] = {}
        if event_types is not None:
            where.append("event_type = ANY(:t)")
            params["t"] = list(event_types)
        if uids is not None:
            where.append("uid = ANY(:u)")
            params["u"] = list(uids)
        clause = f" WHERE {' AND '.join(where)}" if where else ""
        definitions = await self._rows(
            "SELECT uid, event_type, source_system, description, statuses, dedupe_rule "
            f"FROM config.event_definition{clause} ORDER BY event_type",
            **params,
        )
        if not definitions:
            return []
        actions = await self._rows(
            "SELECT event_definition_uid, position, action_type, params "
            "FROM config.event_prerequisite_action WHERE enabled "
            "AND status IN ('approved', 'published') AND event_definition_uid = ANY(:d) "
            "ORDER BY event_definition_uid, position",
            d=[d["uid"] for d in definitions],
        )
        by_event: dict[uuid.UUID, list[dict[str, Any]]] = {}
        for a in actions:
            by_event.setdefault(a["event_definition_uid"], []).append(
                {
                    "position": a["position"],
                    "action_type": a["action_type"],
                    "params": _json(a["params"]),
                }
            )
        for d in definitions:
            d["statuses"] = list(d["statuses"]) if d["statuses"] else None
            d["dedupe_rule"] = _json(d["dedupe_rule"]) or None
            d["prerequisite_actions"] = by_event.get(d["uid"], [])
        return definitions

    async def restart_rules(self) -> list[dict[str, Any]]:
        """The approved, enabled ``restart_step`` actions of every event (the controller reads the
        events a restart makes forgotten)."""
        rows = await self._rows(
            "SELECT d.event_type, a.params FROM config.event_prerequisite_action a "
            "JOIN config.event_definition d ON d.uid = a.event_definition_uid "
            "WHERE a.action_type = 'restart_step' AND a.enabled AND a.status = 'approved' "
            "ORDER BY d.event_type, a.position"
        )
        for r in rows:
            r["params"] = _json(r["params"])
        return rows

    # ------------------------------------------------------------ parameters
    async def parameter(self, key: str, version_uid: uuid.UUID | None) -> dict[str, Any] | None:
        """The value of a named setting: the workflow's own scope first, then ``foundation``."""
        if version_uid is None:
            rows = await self._rows(
                "SELECT param_key, config_scope, value_text, unit FROM config.config_parameter "
                "WHERE param_key = :k AND config_scope = 'foundation'",
                k=key,
            )
        else:
            rows = await self._rows(
                "SELECT p.param_key, p.config_scope, p.value_text, p.unit "
                "FROM config.workflow_version v JOIN config.workflow w ON w.uid = v.workflow_uid "
                "JOIN config.config_parameter p ON p.param_key = :k "
                "AND p.config_scope IN (w.config_scope, 'foundation') "
                "WHERE v.uid = :v ORDER BY (p.config_scope = 'foundation') LIMIT 1",
                k=key,
                v=version_uid,
            )
        return rows[0] if rows else None

    # ------------------------------------------------------------ reference data
    async def data_fields(
        self, keys: Sequence[str] | None = None, uids: Sequence[uuid.UUID] | None = None
    ) -> list[dict[str, Any]]:
        where = []
        params: dict[str, Any] = {}
        if keys is not None:
            where.append("field_key = ANY(:k)")
            params["k"] = list(keys)
        if uids is not None:
            where.append("uid = ANY(:u)")
            params["u"] = list(uids)
        clause = f" WHERE {' AND '.join(where)}" if where else ""
        return await self._rows(
            "SELECT uid, field_key, label, data_type, is_pii, writer_role "
            f"FROM config.data_field{clause} ORDER BY field_key",
            **params,
        )

    async def document_types(self, keys: Sequence[str] | None = None) -> list[dict[str, Any]]:
        clause = " WHERE type_key = ANY(:k)" if keys is not None else ""
        params = {"k": list(keys)} if keys is not None else {}
        return await self._rows(
            f"SELECT uid, type_key, name FROM config.document_type{clause} ORDER BY type_key",
            **params,
        )

    async def reason_codes(self, scope: str | None, code_key: str | None) -> list[dict[str, Any]]:
        where = []
        params: dict[str, Any] = {}
        if scope is not None:
            where.append("scope = :s")
            params["s"] = scope
        if code_key is not None:
            where.append("code_key = :c")
            params["c"] = code_key
        clause = f" WHERE {' AND '.join(where)}" if where else ""
        return await self._rows(
            f"SELECT uid, scope, code_key, name FROM config.reason_code{clause} "
            "ORDER BY scope, code_key",
            **params,
        )

    async def sla_milestones(
        self, keys: Sequence[str] | None = None, uids: Sequence[uuid.UUID] | None = None
    ) -> list[dict[str, Any]]:
        where = []
        params: dict[str, Any] = {}
        if keys is not None:
            where.append("m.milestone_key = ANY(:k)")
            params["k"] = list(keys)
        if uids is not None:
            where.append("m.uid = ANY(:u)")
            params["u"] = list(uids)
        clause = f" WHERE {' AND '.join(where)}" if where else ""
        return await self._rows(
            "SELECT m.uid, m.milestone_key, m.name, m.clock_uid, c.clock_key "
            f"FROM config.sla_milestone m JOIN config.sla_clock c ON c.uid = m.clock_uid{clause} "
            "ORDER BY m.milestone_key",
            **params,
        )

    # ------------------------------------------------------------ adapters and notices
    async def adapter_operations(
        self, adapter_key: str | None, operation_key: str | None
    ) -> list[dict[str, Any]]:
        where = []
        params: dict[str, Any] = {}
        if adapter_key is not None:
            where.append("a.adapter_key = :a")
            params["a"] = adapter_key
        if operation_key is not None:
            where.append("o.operation_key = :o")
            params["o"] = operation_key
        clause = f" WHERE {' AND '.join(where)}" if where else ""
        rows = await self._rows(
            "SELECT o.uid, o.adapter_uid, a.adapter_key, a.name AS adapter_name, "
            "a.owner_system, o.operation_key, o.param_schema, o.idempotent, "
            "o.default_timeout, "
            "EXTRACT(EPOCH FROM o.default_timeout)::float8 AS default_timeout_seconds, "
            "o.max_attempts, o.backoff_seconds "
            "FROM config.adapter_operation o JOIN config.adapter a ON a.uid = o.adapter_uid"
            f"{clause} ORDER BY a.adapter_key, o.operation_key",
            **params,
        )
        for r in rows:
            r["param_schema"] = _json(r["param_schema"])
        return rows

    # ------------------------------------------------------------ calendars
    async def calendar(self, key: str) -> dict[str, Any] | None:
        """A business calendar (its working periods and holidays) in the shape of the workflow
        snapshot's ``calendars``, or None."""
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
            "FROM config.calendar_holiday h WHERE h.calendar_uid = cal.uid)) AS calendar "
            "FROM config.calendar cal WHERE cal.calendar_key = :k",
            k=key,
        )
        return _json(rows[0]["calendar"]) if rows else None

    async def notification_templates(self, keys: Sequence[str] | None) -> list[dict[str, Any]]:
        clause = " WHERE template_key = ANY(:k)" if keys is not None else ""
        params = {"k": list(keys)} if keys is not None else {}
        return await self._rows(
            "SELECT uid, template_key, channel, language, subject, body "
            f"FROM config.notification_template{clause} ORDER BY template_key",
            **params,
        )

    async def notification_audiences(self, keys: Sequence[str] | None) -> list[dict[str, Any]]:
        clause = " WHERE audience_key = ANY(:k)" if keys is not None else ""
        params = {"k": list(keys)} if keys is not None else {}
        return await self._rows(
            "SELECT uid, audience_key, audience_kind, role_key "
            f"FROM config.notification_audience{clause} ORDER BY audience_key",
            **params,
        )
