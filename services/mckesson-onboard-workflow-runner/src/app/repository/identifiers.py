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
    account_key: str | None = None  # the child site it is for; None: the customer's own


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
        account_uid: uuid.UUID | None = None,
    ) -> bool:
        """Record an identifier for the tenant. True if it is new, or was unverified and is now
        verified; False if nothing changed. A verified identifier is never made unverified again."""
        found = await self.session.execute(
            text(
                "INSERT INTO runtime.tenant_id (created_by, updated_by, tenant_uid, "
                "onboarding_case_uid, onboarding_case_account_uid, id_type, id_value, source, "
                "status) VALUES (:sys, :sys, :t, :c, :a, :type, :value, :src, :status) "
                "ON CONFLICT (tenant_uid, id_type, id_value) DO UPDATE SET "
                "status = 'verified', updated_by = :sys "
                "WHERE runtime.tenant_id.status = 'unverified' AND EXCLUDED.status = 'verified' "
                "RETURNING uid"
            ),
            {
                "sys": SYSTEM,
                "t": tenant_uid,
                "c": case_uid,
                "a": account_uid,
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
                "SELECT i.id_type, i.id_value, i.source, i.status, a.account_key "
                "FROM runtime.tenant_id i LEFT JOIN runtime.onboarding_case_account a "
                "ON a.uid = i.onboarding_case_account_uid "
                "WHERE i.tenant_uid = :t AND (i.status = 'verified' OR NOT :only) "
                "ORDER BY i.id_type, i.created_at, i.uid"
            ),
            {"t": tenant_uid, "only": verified_only},
        )
        return [IdentifierRow(r[0], r[1], r[2], r[3], r[4]) for r in rows]

    async def tenant_of(self, id_type: str, id_value: str) -> uuid.UUID | None:
        """The tenant known by this number (a Salesforce Account id), or None."""
        found = await self.session.execute(
            text(
                "SELECT tenant_uid FROM runtime.tenant_id "
                "WHERE id_type = :t AND id_value = :v ORDER BY created_at LIMIT 1"
            ),
            {"t": id_type, "v": id_value},
        )
        row = found.first()
        return uuid.UUID(str(row[0])) if row else None

    async def account_uid(self, case_uid: uuid.UUID, account_key: str) -> uuid.UUID | None:
        """The child site of the onboarding with this key, or None."""
        found = await self.session.execute(
            text(
                "SELECT uid FROM runtime.onboarding_case_account "
                "WHERE onboarding_case_uid = :c AND account_key = :k"
            ),
            {"c": case_uid, "k": account_key},
        )
        row = found.first()
        return uuid.UUID(str(row[0])) if row else None
