"""All database access of the onboarding settings (``config.onboarding_settings`` and the config
tables the
settings screens edit). Routes and the service never touch SQL.

Nothing here commits: ``OnboardingSettingsService`` commits once, at the end of a save. No function
logs
a value, and none writes ``created_by`` as anyone but the person acting.
"""

from __future__ import annotations

import json
import uuid
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

# Held for the length of a save, a release or a reject, so two writers never race for the same
# version number or the same current row (the unique indexes stay as the last line of defence).
_LOCK_KEY = 7_168_240_139_100_081

# The tables whose changes the history can show (their names in ``config.config_change_log``).
LOGGED_TABLES = ("onboarding_settings", "reason_code", "data_field")


def _loads(value: Any) -> Any:
    return json.loads(value) if isinstance(value, str) else value


@dataclass(frozen=True)
class VersionRow:
    uid: uuid.UUID
    version_no: int
    settings: dict[str, Any]
    status: str
    created_by: uuid.UUID
    created_at: datetime
    decided_by: uuid.UUID | None
    decided_at: datetime | None
    hold_reason: str | None
    decision_reason: str | None
    base_version_no: int | None = None


_VERSION_COLUMNS = (
    "uid, version_no, settings, status, created_by, created_at, decided_by, decided_at, "
    "hold_reason, decision_reason, base_version_no"
)


def _version(row: Any) -> VersionRow:
    return VersionRow(
        uid=row[0],
        version_no=row[1],
        settings=_loads(row[2]),
        status=row[3],
        created_by=row[4],
        created_at=row[5],
        decided_by=row[6],
        decided_at=row[7],
        hold_reason=row[8],
        decision_reason=row[9],
        base_version_no=row[10],
    )


@dataclass(frozen=True)
class ReasonRow:
    uid: uuid.UUID
    scope: str
    code_key: str
    name: str


@dataclass(frozen=True)
class FieldRow:
    uid: uuid.UUID
    field_key: str
    label: str
    data_type: str
    writer_role: str
    sensitivity: str
    lockable: bool
    inherit: bool


class OnboardingSettingsRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def commit(self) -> None:
        await self.session.commit()

    async def lock(self) -> None:
        """Serialise the writers of the settings until the transaction ends."""
        await self.session.execute(text("SELECT pg_advisory_xact_lock(:k)"), {"k": _LOCK_KEY})

    # ------------------------------------------------------------------ versions
    async def current(self) -> VersionRow | None:
        row = (
            await self.session.execute(
                text(f"SELECT {_VERSION_COLUMNS} FROM config.onboarding_settings WHERE is_current")
            )
        ).first()
        return _version(row) if row else None

    async def version(self, version_no: int) -> VersionRow | None:
        row = (
            await self.session.execute(
                text(
                    f"SELECT {_VERSION_COLUMNS} FROM config.onboarding_settings WHERE version_no = "
                    f":n"
                ),
                {"n": version_no},
            )
        ).first()
        return _version(row) if row else None

    async def next_version_no(self) -> int:
        return int(
            (
                await self.session.execute(
                    text("SELECT coalesce(max(version_no), 0) + 1 FROM config.onboarding_settings")
                )
            ).scalar_one()
        )

    async def insert_version(
        self,
        version_no: int,
        settings: dict[str, Any],
        *,
        status: str,
        hold_reason: str | None,
        actor: uuid.UUID,
        base_version_no: int | None = None,
    ) -> VersionRow:
        row = (
            await self.session.execute(
                text(
                    "INSERT INTO config.onboarding_settings (created_by, updated_by, version_no, "
                    "settings, status, is_current, hold_reason, base_version_no) "
                    "VALUES (:a, :a, :n, CAST(:s AS jsonb), :st, :cur, :h, :b) "
                    f"RETURNING {_VERSION_COLUMNS}"
                ),
                {
                    "a": actor,
                    "n": version_no,
                    "s": json.dumps(settings),
                    "st": status,
                    "cur": status == "current",
                    "h": hold_reason,
                    "b": base_version_no,
                },
            )
        ).one()
        return _version(row)

    async def supersede(self, uid: uuid.UUID, actor: uuid.UUID) -> None:
        await self.session.execute(
            text(
                "UPDATE config.onboarding_settings SET status = 'superseded', is_current = false, "
                "updated_by = :a WHERE uid = :u"
            ),
            {"u": uid, "a": actor},
        )

    async def make_current(self, uid: uuid.UUID, actor: uuid.UUID) -> None:
        """A held version released by ``actor`` (the table refuses the author)."""
        await self.session.execute(
            text(
                "UPDATE config.onboarding_settings SET status = 'current', is_current = true, "
                "decided_by = :a, decided_at = now(), updated_by = :a WHERE uid = :u"
            ),
            {"u": uid, "a": actor},
        )

    async def reject(self, uid: uuid.UUID, actor: uuid.UUID, reason: str) -> None:
        await self.session.execute(
            text(
                "UPDATE config.onboarding_settings SET status = 'rejected', is_current = false, "
                "decided_by = :a, decided_at = now(), decision_reason = :r, updated_by = :a "
                "WHERE uid = :u"
            ),
            {"u": uid, "a": actor, "r": reason},
        )

    async def held(self, *, older_than: int | None = None) -> list[VersionRow]:
        rows = await self.session.execute(
            text(
                f"SELECT {_VERSION_COLUMNS} FROM config.onboarding_settings WHERE status = 'held' "
                "AND (CAST(:n AS integer) IS NULL OR version_no < :n) ORDER BY version_no"
            ),
            {"n": older_than},
        )
        return [_version(r) for r in rows]

    async def history(self, limit: int, offset: int) -> list[VersionRow]:
        rows = await self.session.execute(
            text(
                f"SELECT {_VERSION_COLUMNS} FROM config.onboarding_settings "
                "ORDER BY version_no DESC LIMIT :l OFFSET :o"
            ),
            {"l": limit, "o": offset},
        )
        return [_version(r) for r in rows]

    async def settings_of(self, version_nos: list[int]) -> dict[int, dict[str, Any]]:
        if not version_nos:
            return {}
        rows = await self.session.execute(
            text(
                "SELECT version_no, settings FROM config.onboarding_settings WHERE version_no = "
                "ANY(:n)"
            ),
            {"n": version_nos},
        )
        return {r[0]: _loads(r[1]) for r in rows}

    # ------------------------------------------------------------------ the change log
    async def log_change(
        self,
        table: str,
        row_uid: uuid.UUID,
        action: str,
        old: Any,
        new: Any,
        *,
        actor: uuid.UUID,
        reason: str | None = None,
    ) -> None:
        await self.session.execute(
            text(
                "INSERT INTO config.config_change_log (created_by, table_name, row_uid, action, "
                "old_values, new_values, txn_id, reason) VALUES (:a, :t, :r, :act, "
                "CAST(:o AS jsonb), CAST(:n AS jsonb), txid_current(), :why)"
            ),
            {
                "a": actor,
                "t": table,
                "r": row_uid,
                "act": action,
                "o": json.dumps(old, default=str),
                "n": json.dumps(new, default=str),
                "why": reason,
            },
        )

    async def change_log(self, limit: int, offset: int) -> list[dict[str, Any]]:
        rows = await self.session.execute(
            text(
                "SELECT table_name, row_uid, action, reason, created_by, created_at, old_values, "
                "new_values FROM config.config_change_log WHERE table_name = ANY(:t) "
                "ORDER BY created_at DESC, uid LIMIT :l OFFSET :o"
            ),
            {"t": list(LOGGED_TABLES), "l": limit, "o": offset},
        )
        return [
            {
                "table_name": r[0],
                "row_uid": str(r[1]),
                "action": r[2],
                "reason": r[3],
                "created_by": str(r[4]),
                "created_at": r[5],
                "old_values": _loads(r[6]),
                "new_values": _loads(r[7]),
            }
            for r in rows
        ]

    # ------------------------------------------------------------------ reference data
    async def freeze_from(self) -> str | None:
        """The freeze date as stored (text), or None when no parameter is set."""
        return (
            await self.session.execute(
                text(
                    "SELECT value_text FROM config.config_parameter "
                    "WHERE param_key = 'onboarding_settings_freeze_from' AND config_scope = "
                    "'foundation'"
                )
            )
        ).scalar_one_or_none()

    async def data_field_keys(self, keys: list[str]) -> set[str]:
        if not keys:
            return set()
        rows = await self.session.execute(
            text("SELECT field_key FROM config.data_field WHERE field_key = ANY(:k)"), {"k": keys}
        )
        return {r[0] for r in rows}

    async def template_keys(self, keys: list[str]) -> set[str]:
        if not keys:
            return set()
        rows = await self.session.execute(
            text(
                "SELECT DISTINCT template_key FROM config.notification_template "
                "WHERE template_key = ANY(:k)"
            ),
            {"k": keys},
        )
        return {r[0] for r in rows}

    # ------------------------------------------------------------------ rejection reasons
    async def reasons(self) -> list[ReasonRow]:
        rows = await self.session.execute(
            text(
                "SELECT uid, scope, code_key, name FROM config.reason_code ORDER BY scope, code_key"
            )
        )
        return [ReasonRow(*r) for r in rows]

    async def reason(self, scope: str, code_key: str) -> ReasonRow | None:
        row = (
            await self.session.execute(
                text(
                    "SELECT uid, scope, code_key, name FROM config.reason_code "
                    "WHERE scope = :s AND code_key = :k"
                ),
                {"s": scope, "k": code_key},
            )
        ).first()
        return ReasonRow(*row) if row else None

    async def insert_reason(
        self, scope: str, code_key: str, name: str, actor: uuid.UUID
    ) -> ReasonRow | None:
        """None when that scope and key exist already."""
        row = (
            await self.session.execute(
                text(
                    "INSERT INTO config.reason_code "
                    "(created_by, updated_by, scope, code_key, name) "
                    "VALUES (:a, :a, :s, :k, :n) ON CONFLICT (scope, code_key) DO NOTHING "
                    "RETURNING uid, scope, code_key, name"
                ),
                {"a": actor, "s": scope, "k": code_key, "n": name},
            )
        ).first()
        return ReasonRow(*row) if row else None

    async def rename_reason(self, uid: uuid.UUID, name: str, actor: uuid.UUID) -> None:
        await self.session.execute(
            text("UPDATE config.reason_code SET name = :n, updated_by = :a WHERE uid = :u"),
            {"u": uid, "n": name, "a": actor},
        )

    # ------------------------------------------------------------------ core data fields
    _FIELD_COLUMNS = "uid, field_key, label, data_type, writer_role, sensitivity, lockable, inherit"

    async def fields(self, keys: list[str]) -> list[FieldRow]:
        rows = await self.session.execute(
            text(
                f"SELECT {self._FIELD_COLUMNS} FROM config.data_field "
                "WHERE field_key = ANY(:k) ORDER BY field_key"
            ),
            {"k": keys},
        )
        return [FieldRow(*r) for r in rows]

    async def update_field(self, uid: uuid.UUID, changes: dict[str, Any], actor: uuid.UUID) -> None:
        # The column names come from the service's whitelist (label, lockable, inherit), never
        # from the request.
        assignments = ", ".join(f"{column} = :{column}" for column in changes)
        await self.session.execute(
            text(f"UPDATE config.data_field SET {assignments}, updated_by = :a WHERE uid = :u"),
            {**changes, "u": uid, "a": actor},
        )

    # ------------------------------------------------------------------ workflow versions
    async def workflow_versions(self) -> list[tuple[str, str | None, int | None]]:
        """Each customer type and the published workflow version a NEW case of it starts on (the
        join ``CaseRepository.current_version_uid`` uses: the type's own assignment wins over the
        default one)."""
        rows = await self.session.execute(
            text(
                "SELECT ct.customer_type_key, w.workflow_key, v.version_no "
                "FROM config.customer_type ct "
                "LEFT JOIN LATERAL ("
                "  SELECT a.workflow_uid, cv.workflow_version_uid "
                "  FROM config.workflow_for_customer_type a "
                "  JOIN config.workflow_current_version cv ON cv.workflow_uid = a.workflow_uid "
                "  JOIN config.workflow_version wv ON wv.uid = cv.workflow_version_uid "
                "  WHERE a.status IN ('approved', 'published') AND wv.status = 'published' "
                "  AND a.for_child = false "
                "  AND (a.customer_type_uid = ct.uid OR a.customer_type_uid IS NULL) "
                "  AND a.valid_from <= now() AND (a.valid_to IS NULL OR a.valid_to > now()) "
                "  ORDER BY (a.customer_type_uid IS NULL), a.valid_from DESC LIMIT 1"
                ") x ON true "
                "LEFT JOIN config.workflow w ON w.uid = x.workflow_uid "
                "LEFT JOIN config.workflow_version v ON v.uid = x.workflow_version_uid "
                "ORDER BY ct.customer_type_key"
            )
        )
        return [(r[0], r[1], r[2]) for r in rows]
