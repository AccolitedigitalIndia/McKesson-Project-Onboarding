"""All database access of the case service. Routes never touch SQL.

Every runtime row is written by the system user (``created_by`` is NOT NULL); the caller's
``X-Actor-Uid`` is attribution only and is not used here yet. No function logs a value.
"""

from __future__ import annotations

import json
import uuid
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Any

from mckesson_db.constants import PROVIDER_SOLUTIONS_TENANT_UID, SYSTEM_USER_UID
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

SYSTEM = str(SYSTEM_USER_UID)
# TODO: phase 1 has one internal tenant that works every case, Provider Solutions. Take the owner
# from a rule (the customer type, a queue) once another internal group takes cases (ADR-0008).
OWNING_TENANT = str(PROVIDER_SOLUTIONS_TENANT_UID)


@dataclass(frozen=True)
class CaseRef:
    """An onboarding and the tenant it belongs to. Every runtime row carries both."""

    uid: uuid.UUID
    tenant_uid: uuid.UUID


@dataclass(frozen=True)
class CaseRow:
    uid: uuid.UUID
    tenant_uid: uuid.UUID
    opportunity_id: str
    primary_user_uid: uuid.UUID | None
    status: str


@dataclass(frozen=True)
class DataField:
    uid: uuid.UUID
    data_type: str


# data_type of a field -> the column of onboarding_case_value that holds it
VALUE_COLUMN = {
    "text": "value_text",
    "code": "value_text",
    "identifier": "value_text",
    "numeric": "value_numeric",
    "date": "value_date",
    "boolean": "value_boolean",
    "json": "value_json",
}


def coerce(data_type: str, value: Any) -> tuple[str, Any] | None:
    """The (column, value) to store for a value of a field, or None if it does not fit its type.

    Strict on purpose: a number sent as text, or a flag sent as a number, is not guessed at.
    """
    if value is None:
        return None
    column = VALUE_COLUMN.get(data_type)
    if column is None:
        return None
    if column == "value_text":
        if isinstance(value, bool) or not isinstance(value, str | int):
            return None
        return column, str(value)
    if column == "value_numeric":
        if isinstance(value, bool) or not isinstance(value, int | float | Decimal):
            return None
        number = Decimal(str(value))
        return (column, number) if number.is_finite() else None  # NaN and Infinity are no amounts
    if column == "value_boolean":
        return (column, value) if isinstance(value, bool) else None
    if column == "value_date":
        if not isinstance(value, str):
            return None
        try:
            return column, date.fromisoformat(value)
        except ValueError:
            return None
    return column, json.dumps(value)  # json: anything that came from JSON


class CaseRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def commit(self) -> None:
        await self.session.commit()

    # ------------------------------------------------------------------ reference data
    async def customer_type_uid(self, key: str) -> uuid.UUID | None:
        return (
            await self.session.execute(
                text("SELECT uid FROM config.customer_type WHERE customer_type_key = :k"),
                {"k": key},
            )
        ).scalar_one_or_none()

    async def current_version_uid(
        self, customer_type_uid: uuid.UUID, *, for_child: bool = False
    ) -> uuid.UUID | None:
        """The published version a new onboarding of this customer type starts on.

        The assignment for the type itself wins over the default (no customer type); only an
        approved or published assignment that is valid now counts, and only a published version.
        ``for_child`` picks the assignments for child onboardings (child-only workflows): a root
        onboarding is never given one, and a child never gets a parent workflow.
        """
        return (
            await self.session.execute(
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

    async def data_fields(self, keys: list[str]) -> dict[str, DataField]:
        if not keys:
            return {}
        found = await self.session.execute(
            text(
                "SELECT field_key, uid, data_type FROM config.data_field WHERE field_key = ANY(:k)"
            ),
            {"k": keys},
        )
        return {r[0]: DataField(r[1], r[2]) for r in found}

    # ------------------------------------------------------------------ the case
    async def case_by_opportunity(self, opportunity_id: str) -> CaseRef | None:
        row = (
            await self.session.execute(
                text(
                    "SELECT uid, tenant_uid FROM runtime.onboarding_case WHERE opportunity_id = :o"
                ),
                {"o": opportunity_id},
            )
        ).first()
        return CaseRef(row[0], row[1]) if row else None

    async def case_by_uid(self, case_uid: uuid.UUID) -> CaseRow | None:
        row = (
            await self.session.execute(
                text(
                    "SELECT uid, tenant_uid, opportunity_id, primary_user_uid, status "
                    "FROM runtime.onboarding_case WHERE uid = :u"
                ),
                {"u": case_uid},
            )
        ).first()
        return CaseRow(*row) if row else None

    async def create_case(
        self,
        tenant_uid: uuid.UUID,
        opportunity_id: str,
        customer_type_uid: uuid.UUID,
        version_uid: uuid.UUID,
    ) -> tuple[CaseRef, bool]:
        """The onboarding for this opportunity, and whether this call created it."""
        created = (
            await self.session.execute(
                text(
                    "INSERT INTO runtime.onboarding_case (created_by, updated_by, tenant_uid, "
                    "owning_tenant_uid, opportunity_id, customer_type_uid, workflow_version_uid) "
                    "VALUES (:sys, :sys, :t, :own, :o, :ct, :v) "
                    "ON CONFLICT (opportunity_id) DO NOTHING RETURNING uid"
                ),
                {
                    "sys": SYSTEM,
                    "t": tenant_uid,
                    "own": OWNING_TENANT,
                    "o": opportunity_id,
                    "ct": customer_type_uid,
                    "v": version_uid,
                },
            )
        ).scalar_one_or_none()
        if created is None:
            existing = await self.case_by_opportunity(opportunity_id)
            assert existing is not None  # the conflict proves it exists
            return existing, False
        await self.session.execute(
            text(
                "INSERT INTO runtime.onboarding_status_history "
                "(created_by, tenant_uid, onboarding_case_uid, from_status, to_status, changed_by) "
                "VALUES (:sys, :t, :c, NULL, 'active', 'system')"
            ),
            {"sys": SYSTEM, "t": tenant_uid, "c": created},
        )
        return CaseRef(created, tenant_uid), True

    async def set_case_primary_user(self, case_uid: uuid.UUID, user_uid: uuid.UUID) -> None:
        await self.session.execute(
            text(
                "UPDATE runtime.onboarding_case SET primary_user_uid = :u, updated_by = :sys "
                "WHERE uid = :c"
            ),
            {"u": user_uid, "c": case_uid, "sys": SYSTEM},
        )

    async def case_owner(self, case_uid: uuid.UUID) -> uuid.UUID | None:
        """The specialist who owns the case now, if any."""
        return (
            await self.session.execute(
                text("SELECT owner_user_uid FROM runtime.onboarding_case WHERE uid = :c"),
                {"c": case_uid},
            )
        ).scalar_one_or_none()

    async def set_case_owner(self, case_uid: uuid.UUID, user_uid: uuid.UUID) -> None:
        await self.session.execute(
            text(
                "UPDATE runtime.onboarding_case SET owner_user_uid = :u, updated_by = :sys, "
                "updated_at = now() WHERE uid = :c"
            ),
            {"u": user_uid, "c": case_uid, "sys": SYSTEM},
        )

    async def may_own_case(self, user_uid: uuid.UUID, case_uid: uuid.UUID) -> bool:
        """An active internal user who belongs to the tenant that works the case and holds an
        active role in it: the kind of user a case may be given to. (Which role is the runner's
        decision; this keeps the integrity check.)"""
        return bool(
            (
                await self.session.execute(
                    text(
                        'SELECT 1 FROM onboard."user" u '
                        "JOIN runtime.onboarding_case c ON c.uid = :c "
                        "JOIN onboard.user_tenant ut "
                        "  ON ut.user_uid = u.uid AND ut.tenant_uid = c.owning_tenant_uid "
                        "JOIN onboard.user_group ug "
                        "  ON ug.user_uid = u.uid AND ug.tenant_uid = c.owning_tenant_uid "
                        "JOIN onboard.auth_group g ON g.uid = ug.group_uid AND g.is_active "
                        "WHERE u.uid = :u AND u.user_type = 'internal' AND u.status = 'active' "
                        "LIMIT 1"
                    ),
                    {"u": user_uid, "c": case_uid},
                )
            ).first()
        )

    async def lock_case(self, case_uid: uuid.UUID) -> None:
        """Serialise the writers of one onboarding's records until the transaction ends, so a retry
        that arrives while the first attempt still runs waits instead of racing it."""
        await self.session.execute(
            text("SELECT pg_advisory_xact_lock(hashtextextended(CAST(:c AS text), 2))"),
            {"c": str(case_uid)},
        )

    async def user_in_tenant(self, user_uid: uuid.UUID, tenant_uid: uuid.UUID) -> bool:
        return bool(
            (
                await self.session.execute(
                    text(
                        "SELECT 1 FROM onboard.user_tenant WHERE user_uid = :u AND tenant_uid = :t"
                    ),
                    {"u": user_uid, "t": tenant_uid},
                )
            ).first()
        )

    async def external_tenant_exists(self, tenant_uid: uuid.UUID) -> bool:
        """The tenant exists and is a customer (external) tenant, not a McKesson one."""
        return bool(
            (
                await self.session.execute(
                    text(
                        "SELECT 1 FROM onboard.tenant WHERE uid = :t AND tenant_type = 'external'"
                    ),
                    {"t": tenant_uid},
                )
            ).first()
        )

    async def user_kind(self, user_uid: uuid.UUID) -> tuple[str, bool] | None:
        """(user_type, is_primary) of the user, None when there is no such user. ``is_primary`` is
        ``onboard.user_addon_info.is_primary`` (false when the user has no such row), read the
        way user-service reads it."""
        row = (
            await self.session.execute(
                text(
                    "SELECT u.user_type, COALESCE(a.is_primary, false) "
                    'FROM onboard."user" u '
                    "LEFT JOIN onboard.user_addon_info a ON a.user_uid = u.uid "
                    "WHERE u.uid = :u"
                ),
                {"u": user_uid},
            )
        ).first()
        return (str(row[0]), bool(row[1])) if row else None

    async def start_case(self, case_uid: uuid.UUID) -> None:
        """The workflow starts now, not when the (empty) onboarding was created at intake. The
        first start counts: the same call again keeps the time."""
        await self.session.execute(
            text(
                "UPDATE runtime.onboarding_case SET started_at = COALESCE(started_at, now()), "
                "updated_by = :sys WHERE uid = :c AND started_at IS NULL"
            ),
            {"sys": SYSTEM, "c": case_uid},
        )

    # ------------------------------------------------------------------ accounts and refs
    async def add_external_ref(
        self,
        case: CaseRef,
        system: str,
        external_id: str,
        account_uid: uuid.UUID | None = None,
    ) -> bool:
        """Record an id of another system against the onboarding (or one of its accounts), so
        later events can find it. False when nothing was written: the id is another onboarding's, or
        this one's already (the caller finds out which with ``external_ref_owner``). An id this
        onboarding holds with no account yet (PUT /external-refs came before PUT /accounts) is
        given its account, so the site is not left without its Salesforce id."""
        inserted = await self.session.execute(
            text(
                "INSERT INTO runtime.external_ref (created_by, updated_by, tenant_uid, "
                "onboarding_case_uid, onboarding_case_account_uid, system, external_id) "
                "VALUES (:sys, :sys, :t, :c, :a, :s, :e) "
                "ON CONFLICT (system, external_id) DO UPDATE SET "
                "onboarding_case_account_uid = EXCLUDED.onboarding_case_account_uid, "
                "updated_by = EXCLUDED.updated_by "
                "WHERE external_ref.onboarding_case_uid = EXCLUDED.onboarding_case_uid "
                "AND external_ref.onboarding_case_account_uid IS NULL "
                "AND EXCLUDED.onboarding_case_account_uid IS NOT NULL RETURNING 1"
            ),
            {
                "sys": SYSTEM,
                "t": case.tenant_uid,
                "c": case.uid,
                "a": account_uid,
                "s": system,
                "e": external_id,
            },
        )
        return inserted.first() is not None

    async def external_ref_owner(self, system: str, external_id: str) -> uuid.UUID | None:
        """The onboarding that already holds this id of that system."""
        return (
            await self.session.execute(
                text(
                    "SELECT onboarding_case_uid FROM runtime.external_ref "
                    "WHERE system = :s AND external_id = :e"
                ),
                {"s": system, "e": external_id},
            )
        ).scalar_one_or_none()

    async def external_ref_account(self, system: str, external_id: str) -> uuid.UUID | None:
        """The account that holds this id of that system (None: held by the onboarding only)."""
        return (
            await self.session.execute(
                text(
                    "SELECT onboarding_case_account_uid FROM runtime.external_ref "
                    "WHERE system = :s AND external_id = :e"
                ),
                {"s": system, "e": external_id},
            )
        ).scalar_one_or_none()

    async def parent_salesforce_id(self, case_uid: uuid.UUID) -> str | None:
        """The Salesforce id held by the parent account of the onboarding, if it has one."""
        return (
            await self.session.execute(
                text(
                    "SELECT r.external_id FROM runtime.onboarding_case_account a "
                    "JOIN runtime.external_ref r ON r.onboarding_case_account_uid = a.uid "
                    "AND r.system = 'salesforce' "
                    "WHERE a.onboarding_case_uid = :c AND a.parent_account_uid IS NULL "
                    "ORDER BY r.created_at LIMIT 1"
                ),
                {"c": case_uid},
            )
        ).scalar_one_or_none()

    async def create_account(
        self,
        case: CaseRef,
        key: str,
        name: str,
        parent_uid: uuid.UUID | None,
    ) -> tuple[uuid.UUID, bool]:
        """An account of the onboarding, and whether this call created it. The same key again
        finds the account it made. An onboarding has one parent: an earlier ``init`` (or an earlier
        event) may have made it under another key, and then it takes this key and name."""
        if parent_uid is None:
            adopted = (
                await self.session.execute(
                    text(
                        "UPDATE runtime.onboarding_case_account SET account_key = :k, name = :n, "
                        "updated_by = :sys WHERE onboarding_case_uid = :c "
                        "AND parent_account_uid IS NULL AND account_key <> :k "
                        "AND NOT EXISTS (SELECT 1 FROM runtime.onboarding_case_account x "
                        "WHERE x.onboarding_case_uid = :c AND x.account_key = :k) RETURNING uid"
                    ),
                    {"sys": SYSTEM, "c": case.uid, "k": key, "n": name},
                )
            ).scalar_one_or_none()
            if adopted is not None:
                return adopted, False
        created = (
            await self.session.execute(
                text(
                    "INSERT INTO runtime.onboarding_case_account (created_by, updated_by, "
                    "tenant_uid, "
                    "onboarding_case_uid, account_key, name, parent_account_uid) "
                    "VALUES (:sys, :sys, :t, :c, :k, :n, :p) "
                    "ON CONFLICT (onboarding_case_uid, account_key) DO NOTHING RETURNING uid"
                ),
                {
                    "sys": SYSTEM,
                    "t": case.tenant_uid,
                    "c": case.uid,
                    "k": key,
                    "n": name,
                    "p": parent_uid,
                },
            )
        ).scalar_one_or_none()
        if created is not None:
            return created, True
        existing = (
            await self.session.execute(
                text(
                    "SELECT uid FROM runtime.onboarding_case_account "
                    "WHERE onboarding_case_uid = :c AND account_key = :k"
                ),
                {"c": case.uid, "k": key},
            )
        ).scalar_one()
        return existing, False

    async def parent_account(self, case_uid: uuid.UUID, tenant_uid: uuid.UUID) -> uuid.UUID:
        """The parent account of the onboarding, the one an account-scope step runs for. A start
        event with ``accounts`` made it; without them it is made here from the tenant (the tenant
        is the customer, the parent account). Copy of ``DecisionWriter.parent_account``."""
        found = (
            await self.session.execute(
                text(
                    "SELECT uid FROM runtime.onboarding_case_account "
                    "WHERE onboarding_case_uid = :c AND parent_account_uid IS NULL"
                ),
                {"c": case_uid},
            )
        ).scalar_one_or_none()
        if found is not None:
            return uuid.UUID(str(found))
        made = (
            await self.session.execute(
                text(
                    "INSERT INTO runtime.onboarding_case_account (created_by, updated_by, "
                    "tenant_uid, onboarding_case_uid, account_key, name) "
                    "SELECT :sys, :sys, t.uid, :c, 'parent', t.name FROM onboard.tenant t "
                    "WHERE t.uid = :t RETURNING uid"
                ),
                {"sys": SYSTEM, "c": case_uid, "t": tenant_uid},
            )
        ).scalar_one()
        return uuid.UUID(str(made))

    # ------------------------------------------------------------------ values and numbers
    async def record_value(
        self,
        case: CaseRef,
        field: DataField,
        column: str,
        value: Any,
        source: str,
        source_system: str,
        account_uid: uuid.UUID | None = None,
        only_if_absent: bool = False,
    ) -> bool:
        """Record a value of the onboarding as a new version. False if it is the current value.

        ``only_if_absent``: a baseline write. A field that already has a current value is left
        alone, so a late or repeated write of the start values never supersedes a newer value.
        ``account_uid``: the value is of that account (a child site), not of the onboarding.
        A version is never changed: the new row supersedes the current one, which stops being
        current. The same value again changes nothing, so a repeated request is harmless.
        """
        cast = "CAST(:v AS jsonb)" if column == "value_json" else ":v"
        current = (
            await self.session.execute(
                text(
                    f"SELECT uid, version_no, ({column} IS NOT DISTINCT FROM {cast}) "
                    "FROM runtime.onboarding_case_value WHERE onboarding_case_uid = :c "
                    "AND data_field_uid = :f AND is_current "
                    "AND onboarding_case_account_uid IS NOT DISTINCT FROM CAST(:a AS uuid)"
                ),
                {"c": case.uid, "f": field.uid, "v": value, "a": account_uid},
            )
        ).first()
        if current is not None and (current[2] or only_if_absent):
            return False
        if current is not None:
            await self.session.execute(
                text(
                    "UPDATE runtime.onboarding_case_value SET is_current = false, "
                    "updated_by = :sys WHERE uid = :u"
                ),
                {"u": current[0], "sys": SYSTEM},
            )
        # The last version, current or not: a value cleared by a restart has no current row, and
        # the next version still follows the ones it had.
        last = (
            await self.session.execute(
                text(
                    "SELECT uid, version_no FROM runtime.onboarding_case_value "
                    "WHERE onboarding_case_uid = :c AND data_field_uid = :f "
                    "AND onboarding_case_account_uid IS NOT DISTINCT FROM CAST(:a AS uuid) "
                    "ORDER BY version_no DESC LIMIT 1"
                ),
                {"c": case.uid, "f": field.uid, "a": account_uid},
            )
        ).first()
        await self.session.execute(
            text(
                f"INSERT INTO runtime.onboarding_case_value (created_by, updated_by, tenant_uid, "
                f"onboarding_case_uid, onboarding_case_account_uid, data_field_uid, version_no, "
                f"{column}, source, source_system, supersedes_uid) "
                f"VALUES (:sys, :sys, :t, :c, CAST(:a AS uuid), :f, :n, {cast}, :src, :s, :sup)"
            ),
            {
                "sys": SYSTEM,
                "t": case.tenant_uid,
                "c": case.uid,
                "a": account_uid,
                "f": field.uid,
                "n": (last[1] + 1) if last is not None else 1,
                "v": value,
                "src": source,
                "s": source_system,
                "sup": last[0] if last is not None else None,
            },
        )
        return True

    async def record_identifier(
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
        verified; False if nothing changed. A verified identifier is never made unverified again.
        (Copy of ``TenantIdRepository.record``.)"""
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

    # ------------------------------------------------------------------ the record check
    async def count_parent_accounts(self, case_uid: uuid.UUID) -> int:
        return int(
            (
                await self.session.execute(
                    text(
                        "SELECT count(*) FROM runtime.onboarding_case_account "
                        "WHERE onboarding_case_uid = :c AND parent_account_uid IS NULL"
                    ),
                    {"c": case_uid},
                )
            ).scalar_one()
        )

    async def count_sites_without_salesforce_id(self, case_uid: uuid.UUID) -> int:
        return int(
            (
                await self.session.execute(
                    text(
                        "SELECT count(*) FROM runtime.onboarding_case_account a "
                        "WHERE a.onboarding_case_uid = :c AND a.parent_account_uid IS NOT NULL "
                        "AND NOT EXISTS (SELECT 1 FROM runtime.external_ref r "
                        "WHERE r.onboarding_case_account_uid = a.uid AND r.system = 'salesforce')"
                    ),
                    {"c": case_uid},
                )
            ).scalar_one()
        )

    async def current_value_keys(self, case_uid: uuid.UUID) -> set[str]:
        rows = await self.session.execute(
            text(
                "SELECT f.field_key FROM runtime.onboarding_case_value v "
                "JOIN config.data_field f ON f.uid = v.data_field_uid "
                "WHERE v.onboarding_case_uid = :c AND v.is_current "
                "AND v.onboarding_case_account_uid IS NULL"
            ),
            {"c": case_uid},
        )
        return {r[0] for r in rows}

    async def identifier_types(self, tenant_uid: uuid.UUID) -> set[str]:
        rows = await self.session.execute(
            text("SELECT id_type FROM runtime.tenant_id WHERE tenant_uid = :t"), {"t": tenant_uid}
        )
        return {r[0] for r in rows}
