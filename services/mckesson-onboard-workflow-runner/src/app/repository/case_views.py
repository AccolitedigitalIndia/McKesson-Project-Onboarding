"""The department case views: templates an administrator edits, and the view built from one.

A template (``config.case_view_template``) has versions: one ``published`` (what viewers get), at
most one ``draft`` (what the administrator edits) and older ``superseded`` ones. It names the header
fields every viewer sees and, through ``config.case_view_field``, the data fields it shows.
``config.case_view_role`` says which template a role gets.

A field can be shown to a department only if it is classified ``public`` or ``internal`` and is not
personal data: that is checked on every save and again on publish. Nothing here logs a value.
"""

from __future__ import annotations

import json
import uuid
from dataclasses import dataclass, field
from typing import Any

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

SHOWABLE = "d.sensitivity IN ('public', 'internal') AND NOT d.is_pii"
HEADER_FIELDS = ("customer_name", "case_id", "status", "opportunity", "own_progress")


@dataclass(frozen=True)
class FieldRow:
    key: str
    label: str
    data_type: str


@dataclass
class TemplateRow:
    uid: uuid.UUID
    code: str
    version_no: int
    status: str
    name: str
    department: str | None
    header_fields: list[str]
    fields: list[FieldRow] = field(default_factory=list)


class CaseViewRepository:
    def __init__(self, session: AsyncSession, actor: uuid.UUID | str) -> None:
        self.session = session
        self.actor = str(actor)

    async def codes_for_roles(self, roles: list[str]) -> list[str]:
        """The templates of all of ``roles`` that have one, each once (by role, alphabetical)."""
        rows = await self.session.execute(
            text(
                "SELECT template_code FROM config.case_view_role "
                "WHERE role = ANY(CAST(:r AS text[])) ORDER BY role"
            ),
            {"r": sorted(roles)},
        )
        return list(dict.fromkeys(str(r[0]) for r in rows))

    async def _fields(self, template_uid: uuid.UUID) -> list[FieldRow]:
        rows = await self.session.execute(
            text(
                "SELECT d.field_key, d.label, d.data_type FROM config.case_view_field f "
                "JOIN config.data_field d ON d.uid = f.data_field_uid "
                "WHERE f.template_uid = :t ORDER BY f.position"
            ),
            {"t": template_uid},
        )
        return [FieldRow(*r) for r in rows]

    async def get(self, code: str, status: str) -> TemplateRow | None:
        row = (
            await self.session.execute(
                text(
                    "SELECT uid, code, version_no, status, name, department, header_fields "
                    "FROM config.case_view_template WHERE code = :c AND status = :s"
                ),
                {"c": code, "s": status},
            )
        ).first()
        if row is None:
            return None
        header = row[6] if isinstance(row[6], list) else json.loads(row[6])
        template = TemplateRow(row[0], row[1], row[2], row[3], row[4], row[5], list(header))
        template.fields = await self._fields(template.uid)
        return template

    async def summaries(self) -> list[dict[str, Any]]:
        rows = await self.session.execute(
            text(
                "SELECT code, max(name) FILTER (WHERE status = 'published'), "
                "max(version_no) FILTER (WHERE status = 'published'), "
                "bool_or(status = 'draft'), max(department) "
                "FROM config.case_view_template GROUP BY code ORDER BY code"
            )
        )
        return [
            {
                "code": r[0],
                "name": r[1] or r[0],
                "published_version": r[2],
                "has_draft": bool(r[3]),
                "department": r[4],
            }
            for r in rows
        ]

    async def roles_of_template(self, code: str) -> list[str]:
        rows = await self.session.execute(
            text("SELECT role FROM config.case_view_role WHERE template_code = :c ORDER BY role"),
            {"c": code},
        )
        return [r[0] for r in rows]

    async def showable_fields(self) -> list[FieldRow]:
        rows = await self.session.execute(
            text(
                f"SELECT d.field_key, d.label, d.data_type FROM config.data_field d "
                f"WHERE {SHOWABLE} ORDER BY d.label"
            )
        )
        return [FieldRow(*r) for r in rows]

    async def not_showable(self, keys: list[str]) -> list[str]:
        """Of ``keys``, those that do not exist or may not be shown to a department."""
        ok = (
            await self.session.execute(
                text(
                    f"SELECT d.field_key FROM config.data_field d "
                    f"WHERE d.field_key = ANY(CAST(:k AS text[])) AND {SHOWABLE}"
                ),
                {"k": keys},
            )
        ).scalars()
        return sorted(set(keys) - set(ok))

    async def _lock(self, code: str) -> None:
        """Serialize the writers of one template until the transaction ends, so two first saves do
        not both insert the draft (one-draft index) or take the same version number."""
        await self.session.execute(
            text("SELECT pg_advisory_xact_lock(hashtext(:k))"), {"k": f"case_view:{code}"}
        )

    async def save_draft(
        self, code: str, name: str, header: list[str], keys: list[str]
    ) -> TemplateRow:
        """Create the draft (a copy of the published version) if there is none, then replace its
        name, header and fields."""
        await self._lock(code)
        draft = await self.get(code, "draft")
        if draft is None:
            base = await self.get(code, "published")
            version = (
                await self.session.execute(
                    text(
                        "SELECT coalesce(max(version_no), 0) + 1 FROM config.case_view_template "
                        "WHERE code = :c"
                    ),
                    {"c": code},
                )
            ).scalar_one()
            uid = (
                await self.session.execute(
                    text(
                        "INSERT INTO config.case_view_template (created_by, updated_by, code, "
                        "version_no, status, name, department, header_fields) VALUES (:a, :a, :c, "
                        ":v, 'draft', :n, :d, CAST(:h AS jsonb)) RETURNING uid"
                    ),
                    {
                        "a": self.actor,
                        "c": code,
                        "v": version,
                        "n": name,
                        "d": base.department if base else None,
                        "h": json.dumps(header),
                    },
                )
            ).scalar_one()
        else:
            uid = draft.uid
            await self.session.execute(
                text(
                    "UPDATE config.case_view_template SET name = :n, header_fields = "
                    "CAST(:h AS jsonb), updated_by = :a, updated_at = now() WHERE uid = :u"
                ),
                {"n": name, "h": json.dumps(header), "a": self.actor, "u": uid},
            )
        await self.session.execute(
            text("DELETE FROM config.case_view_field WHERE template_uid = :t"), {"t": uid}
        )
        for position, key in enumerate(keys, start=1):
            await self.session.execute(
                text(
                    "INSERT INTO config.case_view_field (created_by, updated_by, template_uid, "
                    "data_field_uid, position) SELECT :a, :a, :t, d.uid, :p "
                    "FROM config.data_field d WHERE d.field_key = :k"
                ),
                {"a": self.actor, "t": uid, "p": position, "k": key},
            )
        await self._log("update", uid, {"code": code, "header": header, "fields": keys})
        result = await self.get(code, "draft")
        assert result is not None
        return result

    async def publish(self, code: str) -> TemplateRow | None:
        """Make the draft the published version (the old one becomes ``superseded``)."""
        await self._lock(code)
        draft = await self.get(code, "draft")
        if draft is None:
            return None
        await self.session.execute(
            text(
                "UPDATE config.case_view_template SET status = 'superseded', updated_by = :a, "
                "updated_at = now() WHERE code = :c AND status = 'published'"
            ),
            {"a": self.actor, "c": code},
        )
        await self.session.execute(
            text(
                "UPDATE config.case_view_template SET status = 'published', published_at = now(), "
                "published_by = :a, updated_by = :a, updated_at = now() WHERE uid = :u"
            ),
            {"a": self.actor, "u": draft.uid},
        )
        await self._log("publish", draft.uid, {"code": code, "version_no": draft.version_no})
        return await self.get(code, "published")

    async def _log(self, action: str, row_uid: uuid.UUID, new: dict[str, Any]) -> None:
        await self.session.execute(
            text(
                "INSERT INTO config.config_change_log (created_by, table_name, row_uid, action, "
                "new_values, txn_id) VALUES (:a, 'case_view_template', :r, :x, "
                "CAST(:n AS jsonb), txid_current())"
            ),
            {"a": self.actor, "r": row_uid, "x": action, "n": json.dumps(new)},
        )

    async def header(self, case_uid: uuid.UUID, departments: list[str] | None) -> dict[str, Any]:
        """The values of every header field for a case (the template picks which to send). With
        ``departments``, ``own_progress`` counts the tasks of all of them."""
        row = (
            await self.session.execute(
                text(
                    "SELECT t.name, c.uid, c.status, c.opportunity_id "
                    "FROM runtime.onboarding_case c "
                    "JOIN onboard.tenant t ON t.uid = c.tenant_uid WHERE c.uid = :c"
                ),
                {"c": case_uid},
            )
        ).one()
        progress: dict[str, int] | None = None
        if departments:
            done, total = (
                await self.session.execute(
                    text(
                        "SELECT count(*) FILTER (WHERE status = 'done'), count(*) "
                        "FROM runtime.task WHERE onboarding_case_uid = :c "
                        "AND split_part(for_role, '.', 1) = ANY(CAST(:d AS text[])) "
                        "AND status <> 'cancelled'"
                    ),
                    {"c": case_uid, "d": departments},
                )
            ).one()
            progress = {"done": int(done), "total": int(total)}
        return {
            "customer_name": row[0],
            "case_id": str(row[1]),
            "status": row[2],
            "opportunity": row[3],
            "own_progress": progress,
        }

    async def values(self, case_uid: uuid.UUID, keys: list[str]) -> dict[str, Any]:
        rows = await self.session.execute(
            text(
                "SELECT d.field_key, v.value_text, v.value_numeric, v.value_date, v.value_boolean, "
                "v.value_json FROM runtime.onboarding_case_value v "
                "JOIN config.data_field d ON d.uid = v.data_field_uid "
                "WHERE v.onboarding_case_uid = :c AND v.is_current "
                "AND v.onboarding_case_account_uid IS NULL "
                f"AND d.field_key = ANY(CAST(:k AS text[])) AND {SHOWABLE}"
            ),
            {"c": case_uid, "k": keys},
        )
        return {r[0]: next((x for x in r[1:] if x is not None), None) for r in rows}
