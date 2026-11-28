"""Tenant identifiers: the numbers a customer is known by (a HIN), in ``runtime.tenant_id``.

An identifier belongs to the **tenant**, not to one onboarding: it is kept when the onboarding that
learned it ends. The type is one of ``TenantIdType`` (a Python enum, with a CHECK in the table). The
same value is recorded once. No function logs a value: ids and counts only (ADR-0005).
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.repository.intake import SYSTEM


@dataclass(frozen=True)
class IdentifierRow:
    id_type: str
    id_value: str
    source: str
    status: str


class TenantIdRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def record(
        self,
        tenant_uid: uuid.UUID,
        case_uid: uuid.UUID | None,
        id_type: str,
        id_value: str,
        source: str,
        status: str = "unverified",
    ) -> bool:
        """Record an identifier for the tenant. True if it is new, or was unverified and is now
        verified; False if nothing changed. A verified identifier is never made unverified again."""
        found = await self.session.execute(
            text(
                "INSERT INTO runtime.tenant_id (created_by, updated_by, tenant_uid, "
                "onboarding_case_uid, id_type, id_value, source, status) "
                "VALUES (:sys, :sys, :t, :c, :type, :value, :src, :status) "
                "ON CONFLICT (tenant_uid, id_type, id_value) DO UPDATE SET "
                "status = 'verified', updated_by = :sys "
                "WHERE runtime.tenant_id.status = 'unverified' AND EXCLUDED.status = 'verified' "
                "RETURNING uid"
            ),
            {
                "sys": SYSTEM,
                "t": tenant_uid,
                "c": case_uid,
                "type": id_type,
                "value": id_value,
                "src": source,
                "status": status,
            },
        )
        return found.first() is not None

    async def for_tenant(
        self, tenant_uid: uuid.UUID, *, verified_only: bool = False
    ) -> list[IdentifierRow]:
        rows = await self.session.execute(
            text(
                "SELECT id_type, id_value, source, status FROM runtime.tenant_id "
                "WHERE tenant_uid = :t AND (status = 'verified' OR NOT :only) "
                "ORDER BY id_type, created_at, uid"
            ),
            {"t": tenant_uid, "only": verified_only},
        )
        return [IdentifierRow(r[0], r[1], r[2], r[3]) for r in rows]
