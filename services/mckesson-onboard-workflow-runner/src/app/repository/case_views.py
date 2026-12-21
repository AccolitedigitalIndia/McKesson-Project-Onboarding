"""What the runner reads of a case to build its department view (``routes/case_views.py``).

The templates an administrator edits (``config.case_view_*``) are the configurator-service's: the
runner reads the published one through ``app.config_client``. This reads the case itself: the
header (customer name from the user-service, status, progress) and the values of the fields a
template shows.
"""

from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.config_client import current as current_catalog
from app.identity import current as current_identity

HEADER_FIELDS = ("customer_name", "case_id", "status", "opportunity", "own_progress")


class CaseViewRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def header(self, case_uid: uuid.UUID, departments: list[str] | None) -> dict[str, Any]:
        """The values of every header field for a case (the template picks which to send). With
        ``departments``, ``own_progress`` counts the tasks of all of them."""
        row = (
            await self.session.execute(
                text(
                    "SELECT c.tenant_uid, c.uid, c.status, c.opportunity_id "
                    "FROM runtime.onboarding_case c WHERE c.uid = :c"
                ),
                {"c": case_uid},
            )
        ).one()
        tenants = await current_identity().tenants([row[0]])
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
            "customer_name": tenants[row[0]].name if row[0] in tenants else "",
            "case_id": str(row[1]),
            "status": row[2],
            "opportunity": row[3],
            "own_progress": progress,
        }

    async def values(self, case_uid: uuid.UUID, keys: list[str]) -> dict[str, Any]:
        """The current value of each field key given (the caller passes only keys that may be
        shown to a department)."""
        if not keys:
            return {}
        fields = await current_catalog().data_fields_by_key(keys)
        by_uid = {f.uid: key for key, f in fields.items()}
        if not by_uid:
            return {}
        rows = await self.session.execute(
            text(
                "SELECT v.data_field_uid, v.value_text, v.value_numeric, v.value_date, "
                "v.value_boolean, v.value_json FROM runtime.onboarding_case_value v "
                "WHERE v.onboarding_case_uid = :c AND v.is_current "
                "AND v.onboarding_case_account_uid IS NULL "
                "AND v.data_field_uid = ANY(CAST(:f AS uuid[]))"
            ),
            {"c": case_uid, "f": list(by_uid)},
        )
        return {by_uid[r[0]]: next((x for x in r[1:] if x is not None), None) for r in rows}
