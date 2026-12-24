"""Business logic of the onboarding settings (MPL-1081 / MPL-1082), between the routes and
``OnboardingSettingsRepository``.

What lives here, and why in the case service: the settings are the requirements of an onboarding
case (which opportunity fields it needs, how the start checks look the customer up, which notices go
out), so
the service that owns the case owns them. The workflow runner is a client of ``current()``.

* **Versioned document** (``config.onboarding_settings``): a save adds the next version; it never
edits
  one. The newest applied version is ``current``; earlier ones are ``superseded``.
* **Freeze**: on and after ``onboarding_settings_freeze_from`` (UTC) a save is stored ``held`` and
  changes nothing until a DIFFERENT person releases it (or someone rejects it). The freeze applies
  to the versioned document as a HOLD; the rejection reasons and the core data fields are not
  versioned, so after the freeze those writes are refused (409 ``frozen``) instead.
* **Refusals** have stable codes and name fields, sources and templates, never values.

Every state change is one structured event with ids, counts and the NAMES of the sections changed
(never a value), and a ``duration_ms`` (ADR-0005). Every write also goes to
``config.config_change_log`` with the old and new values (no personal data lives in settings).
"""

from __future__ import annotations

import uuid
from collections.abc import Callable
from datetime import UTC, date, datetime
from typing import Any

from mckesson_logging import get_logger
from pydantic import ValidationError
from shared_api.onboarding_settings import (
    DEFAULTS,
    OPPORTUNITY_FIELDS,
    UNKNOWN_TEMPLATE,
    ChangeLogEntry,
    CoreDataField,
    CoreDataFieldPatch,
    CurrentSettings,
    HeldOut,
    HistoryEntry,
    HistoryOut,
    OnboardingSettings,
    OnboardingSettingsOverview,
    OnboardingSettingsPatch,
    Refusal,
    RejectionReason,
    RejectionReasonNew,
    SaveResult,
    VersionOut,
    WorkflowVersionOut,
    changed_sections,
    classify_required_fields,
    defaults,
    merge,
    refusals,
)

from app.audit import Stopwatch
from app.errors import ApiError
from app.onboarding_settings_repository import (
    FieldRow,
    OnboardingSettingsRepository,
    ReasonRow,
    VersionRow,
)

log = get_logger(__name__)

# The freeze date of Release 1 (Feb 3), used only if the parameter row has been deleted.
DEFAULT_FREEZE_FROM = "2027-02-03"

AFTER_FREEZE = "after_freeze"
SUPERSEDED = "superseded"
MAX_PAGE = 100


def utc_now() -> datetime:
    return datetime.now(UTC)


class OnboardingSettingsService:
    def __init__(
        self,
        repo: OnboardingSettingsRepository,
        *,
        max_lookup_budget_seconds: int,
        now: Callable[[], datetime] = utc_now,
    ) -> None:
        self._repo = repo
        self._budget = max_lookup_budget_seconds
        self._now = now

    # ------------------------------------------------------------------ reading
    def _document(self, row: VersionRow) -> OnboardingSettings:
        """The document of a stored version. One that no longer parses (a manual edit of the
        table) is not served and not allowed to stop a case: the defaults stand in, loudly."""
        try:
            return OnboardingSettings.model_validate(row.settings)
        except ValidationError:
            log.error("onboarding_settings_unreadable", version_no=row.version_no)
            return defaults()

    async def current(self) -> CurrentSettings:
        """The current version and its document. With no version (an empty table) the defaults,
        as version 0: it never raises for a missing row."""
        watch = Stopwatch()
        row = await self._repo.current()
        if row is None:
            log.warning("onboarding_settings_defaults_served", duration_ms=watch.ms)
            return CurrentSettings(version_no=0, settings=defaults())
        return CurrentSettings(version_no=row.version_no, settings=self._document(row))

    async def _freeze(self) -> tuple[str | None, bool]:
        """(the freeze date as stored, whether it has begun). The day begins at 00:00 UTC. A date
        that cannot be read counts as begun: the safe side of a hold is to hold."""
        stored = await self._repo.freeze_from()
        if stored is None:
            # the migration seeds the parameter: a missing row is a deleted one, and a deleted
            # setting must not lift the freeze. The date written in the Jira ticket stands in.
            log.error("onboarding_settings_freeze_date_missing", used_default=DEFAULT_FREEZE_FROM)
            stored = DEFAULT_FREEZE_FROM
        try:
            start = date.fromisoformat(stored.strip())
        except ValueError:
            log.error("onboarding_settings_freeze_date_invalid")
            return stored, True
        return stored, self._now().astimezone(UTC).date() >= start

    async def overview(self) -> OnboardingSettingsOverview:
        watch = Stopwatch()
        current = await self.current()
        stored, frozen = await self._freeze()
        held = [
            HeldOut(
                version_no=row.version_no,
                created_by=str(row.created_by),
                created_at=row.created_at,
                hold_reason=row.hold_reason,
                changed_sections=changed_sections(current.settings, self._document(row)),
            )
            for row in await self._repo.held()
        ]
        fields = await self._repo.fields(list(OPPORTUNITY_FIELDS))
        overview = OnboardingSettingsOverview(
            version_no=current.version_no,
            settings=current.settings,
            freeze_from=stored,
            frozen=frozen,
            held=held,
            rejection_reasons=[_reason_out(r) for r in await self._repo.reasons()],
            core_data_fields=[_field_out(f) for f in fields],
            workflow_versions=await self.workflow_versions(),
        )
        log.info(
            "onboarding_settings_read",
            version_no=current.version_no,
            held=len(held),
            duration_ms=watch.ms,
        )
        return overview

    async def get_version(self, version_no: int) -> VersionOut:
        row = await self._repo.version(version_no)
        if row is None:
            raise ApiError(404, "version_not_found", "There is no such settings version")
        return VersionOut(
            version_no=row.version_no,
            status=row.status,
            settings=self._document(row),
            created_by=str(row.created_by),
            created_at=row.created_at,
            decided_by=str(row.decided_by) if row.decided_by else None,
            decided_at=row.decided_at,
            hold_reason=row.hold_reason,
            decision_reason=row.decision_reason,
        )

    async def history(self, limit: int, offset: int, *, include_log: bool) -> HistoryOut:
        watch = Stopwatch()
        limit = max(1, min(limit, MAX_PAGE))
        offset = max(0, offset)
        rows = await self._repo.history(limit, offset)
        # each version is compared with the version number before it, whether that was applied,
        # held or rejected: the sections it changed, not the values
        before = await self._repo.settings_of([r.version_no - 1 for r in rows if r.version_no > 1])
        versions = [
            HistoryEntry(
                version_no=r.version_no,
                status=r.status,
                created_by=str(r.created_by),
                created_at=r.created_at,
                decided_by=str(r.decided_by) if r.decided_by else None,
                decided_at=r.decided_at,
                hold_reason=r.hold_reason,
                decision_reason=r.decision_reason,
                changed_sections=changed_sections(before[r.version_no - 1], r.settings)
                if r.version_no - 1 in before
                else [],
            )
            for r in rows
        ]
        entries = (
            [ChangeLogEntry(**e) for e in await self._repo.change_log(limit, offset)]
            if include_log
            else None
        )
        log.info("onboarding_settings_history_read", count=len(versions), duration_ms=watch.ms)
        return HistoryOut(versions=versions, limit=limit, offset=offset, log=entries)

    async def workflow_versions(self) -> list[WorkflowVersionOut]:
        return [
            WorkflowVersionOut(customer_type=ct, workflow_key=key, version_no=no)
            for ct, key, no in await self._repo.workflow_versions()
        ]

    # ------------------------------------------------------------------ validating
    async def _refuse_if_invalid(self, settings: OnboardingSettings, *, actor: uuid.UUID) -> None:
        """422 with the code of the first refusal. The ones that need no database first."""
        problems = refusals(settings, max_lookup_budget_seconds=self._budget)
        if not problems:
            known = await self._repo.data_field_keys(settings.required_fields)
            problems = classify_required_fields(settings.required_fields, known)
        if not problems:
            wanted = sorted(set(settings.notification_mappings.values()))
            found = await self._repo.template_keys(wanted)
            missing = [key for key in wanted if key not in found]
            if missing:
                problems = [Refusal(code=UNKNOWN_TEMPLATE, names=missing)]
        if problems:
            first = problems[0]
            log.warning(
                "onboarding_settings_refused",
                code=first.code,
                names=first.names,
                user_id=str(actor),
            )
            raise ApiError(422, first.code, first.message)

    # ------------------------------------------------------------------ saving
    async def save(
        self, actor: uuid.UUID, settings: OnboardingSettings, *, base_version_no: int | None = None
    ) -> SaveResult:
        """PUT: ``settings`` replaces the document. A new current version, a held one after the
        freeze, or nothing when the document is the current one."""
        watch = Stopwatch()
        await self._refuse_if_invalid(settings, actor=actor)
        await self._repo.lock()
        current = await self.current()
        if base_version_no is not None and base_version_no != current.version_no:
            log.warning(
                "onboarding_settings_conflict",
                base_version_no=base_version_no,
                version_no=current.version_no,
                user_id=str(actor),
            )
            raise ApiError(
                409,
                "conflict",
                "The settings changed since they were read: read them again and retry",
            )
        sections = changed_sections(current.settings, settings)
        if not sections:
            await self._repo.commit()  # nothing written: ends the read transaction
            log.info(
                "onboarding_settings_unchanged", version_no=current.version_no, duration_ms=watch.ms
            )
            return SaveResult(state="unchanged", version_no=current.version_no, unchanged=True)
        _, frozen = await self._freeze()
        version_no = await self._repo.next_version_no()
        document = settings.model_dump(mode="json")
        if frozen:
            row = await self._repo.insert_version(
                version_no,
                document,
                status="held",
                hold_reason=AFTER_FREEZE,
                actor=actor,
                base_version_no=current.version_no,
            )
            await self._repo.log_change(
                "onboarding_settings",
                row.uid,
                "insert",
                None,
                {"version_no": version_no, "status": "held", "changed_sections": sections},
                actor=actor,
                reason=AFTER_FREEZE,
            )
            await self._repo.commit()
            log.info(
                "onboarding_settings_held",
                version_no=version_no,
                changed_sections=sections,
                reason=AFTER_FREEZE,
                user_id=str(actor),
                duration_ms=watch.ms,
            )
            return SaveResult(
                state="held",
                version_no=version_no,
                hold_reason=AFTER_FREEZE,
                changed_sections=sections,
            )
        previous = await self._repo.current()
        if previous is not None:
            await self._repo.supersede(previous.uid, actor)
            await self._repo.log_change(
                "onboarding_settings",
                previous.uid,
                "update",
                {"status": "current"},
                {"status": SUPERSEDED, "by_version_no": version_no},
                actor=actor,
            )
        row = await self._repo.insert_version(
            version_no, document, status="current", hold_reason=None, actor=actor
        )
        await self._repo.log_change(
            "onboarding_settings",
            row.uid,
            "insert",
            None,
            {"version_no": version_no, "status": "current", "changed_sections": sections},
            actor=actor,
        )
        await self._repo.commit()
        log.info(
            "onboarding_settings_applied",
            version_no=version_no,
            changed_sections=sections,
            user_id=str(actor),
            duration_ms=watch.ms,
        )
        return SaveResult(state="applied", version_no=version_no, changed_sections=sections)

    async def patch(
        self,
        actor: uuid.UUID,
        patch: OnboardingSettingsPatch,
        *,
        base_version_no: int | None = None,
    ) -> SaveResult:
        """PATCH: the sections named replace those of the CURRENT document (see ``merge``).

        The lock is taken before the current document is read, so two patches at once are applied
        one after the other, each on top of the other's result (the lock is held to the commit and
        ``save`` takes it again, which the same transaction may do)."""
        await self._repo.lock()
        current = await self.current()
        try:
            merged = merge(current.settings, patch)
        except ValidationError:
            raise ApiError(
                422, "validation_error", "Invalid request: the merged settings are not valid"
            ) from None
        return await self.save(actor, merged, base_version_no=base_version_no)

    # ------------------------------------------------------------------ for the audit record
    async def audit_settings(self) -> dict[str, Any]:
        """What the audit record keeps of the settings: the current version and its document, and
        which versions are held. The document is configuration (field names, numbers), never
        personal data."""
        current = await self._repo.current()
        return {
            "key": "onboarding_settings",
            "version_no": current.version_no if current else None,
            "settings": current.settings if current else None,
            "held": [v.version_no for v in await self._repo.held()],
        }

    async def audit_reason(self, scope: str, code_key: str) -> dict[str, Any] | None:
        row = await self._repo.reason(scope, code_key)
        return None if row is None else {"key": f"{scope}.{code_key}", "name": row.name}

    async def audit_field(self, field_key: str) -> dict[str, Any] | None:
        rows = await self._repo.fields([field_key]) if field_key in OPPORTUNITY_FIELDS else []
        if not rows:
            return None
        row = rows[0]
        return {
            "key": row.field_key,
            "label": row.label,
            "lockable": row.lockable,
            "inherit": row.inherit,
        }

    # ------------------------------------------------------------------ the held versions
    async def _held(self, version_no: int) -> VersionRow:
        row = await self._repo.version(version_no)
        if row is None:
            raise ApiError(404, "version_not_found", "There is no such settings version")
        if row.status != "held":
            raise ApiError(409, "not_held", "That version is not held")
        return row

    async def release(self, actor: uuid.UUID, version_no: int) -> SaveResult:
        """A held version becomes current, released by someone other than its author. The older
        held versions are rejected (superseded). The document is checked again first."""
        watch = Stopwatch()
        await self._repo.lock()
        row = await self._held(version_no)
        if row.created_by == actor:
            log.warning(
                "onboarding_settings_release_refused",
                version_no=version_no,
                reason="same_person",
                user_id=str(actor),
            )
            raise ApiError(
                409,
                "same_person",
                "A held version is released by a different person than its author",
            )
        try:
            document = OnboardingSettings.model_validate(row.settings)
        except ValidationError:
            # never stand the defaults in for a held document: releasing would publish them under
            # this version number
            log.error("onboarding_settings_unreadable", version_no=version_no)
            raise ApiError(
                422, "held_version_unreadable", "That held version is no longer a valid document"
            ) from None
        await self._refuse_if_invalid(document, actor=actor)
        current = await self._repo.current()
        if current is not None and row.base_version_no != current.version_no:
            # A held version is a full copy of the document it was saved on. Releasing it over a
            # different current version would silently undo the changes made in between.
            log.warning(
                "onboarding_settings_release_refused",
                version_no=version_no,
                reason="base_changed",
                base_version_no=row.base_version_no,
                current_version_no=current.version_no,
                user_id=str(actor),
            )
            raise ApiError(
                409,
                "base_changed",
                "The settings changed after this version was saved: reject it and save again",
            )
        sections = changed_sections(current.settings if current else DEFAULTS, document)
        if current is not None:
            await self._repo.supersede(current.uid, actor)
            await self._repo.log_change(
                "onboarding_settings",
                current.uid,
                "update",
                {"status": "current"},
                {"status": SUPERSEDED, "by_version_no": version_no},
                actor=actor,
            )
        await self._repo.make_current(row.uid, actor)
        await self._repo.log_change(
            "onboarding_settings",
            row.uid,
            "approve",
            {"status": "held"},
            {"status": "current", "changed_sections": sections},
            actor=actor,
            reason=row.hold_reason,
        )
        older = await self._repo.held(older_than=version_no)
        for stale in older:
            await self._repo.reject(stale.uid, actor, SUPERSEDED)
            await self._repo.log_change(
                "onboarding_settings",
                stale.uid,
                "update",
                {"status": "held"},
                {"status": "rejected"},
                actor=actor,
                reason=SUPERSEDED,
            )
        await self._repo.commit()
        log.info(
            "onboarding_settings_released",
            version_no=version_no,
            rejected_older=len(older),
            changed_sections=sections,
            user_id=str(actor),
            duration_ms=watch.ms,
        )
        return SaveResult(state="applied", version_no=version_no, changed_sections=sections)

    async def reject(self, actor: uuid.UUID, version_no: int, reason: str) -> VersionOut:
        watch = Stopwatch()
        await self._repo.lock()
        row = await self._held(version_no)
        await self._repo.reject(row.uid, actor, reason)
        await self._repo.log_change(
            "onboarding_settings",
            row.uid,
            "update",
            {"status": "held"},
            {"status": "rejected"},
            actor=actor,
            reason=reason,
        )
        await self._repo.commit()
        log.info(
            "onboarding_settings_rejected",
            version_no=version_no,
            user_id=str(actor),
            duration_ms=watch.ms,
        )
        return await self.get_version(version_no)

    # ------------------------------------------------------------------ not versioned
    async def _refuse_if_frozen(self, actor: uuid.UUID, what: str) -> None:
        _, frozen = await self._freeze()
        if frozen:
            log.warning(
                "onboarding_settings_write_refused", what=what, reason="frozen", user_id=str(actor)
            )
            raise ApiError(
                409, "frozen", "Onboarding settings are frozen: this change cannot be made now"
            )

    async def reasons(self) -> list[RejectionReason]:
        return [_reason_out(r) for r in await self._repo.reasons()]

    async def add_reason(self, actor: uuid.UUID, body: RejectionReasonNew) -> RejectionReason:
        watch = Stopwatch()
        await self._refuse_if_frozen(actor, "rejection_reason")
        row = await self._repo.insert_reason(body.scope, body.code_key, body.name, actor)
        if row is None:
            raise ApiError(409, "already_exists", "That rejection reason exists already")
        await self._repo.log_change(
            "reason_code",
            row.uid,
            "insert",
            None,
            {"scope": row.scope, "code_key": row.code_key, "name": row.name},
            actor=actor,
        )
        await self._repo.commit()
        log.info(
            "rejection_reason_added",
            scope=body.scope,
            code_key=body.code_key,
            user_id=str(actor),
            duration_ms=watch.ms,
        )
        return _reason_out(row)

    async def rename_reason(
        self, actor: uuid.UUID, scope: str, code_key: str, name: str
    ) -> RejectionReason:
        watch = Stopwatch()
        await self._refuse_if_frozen(actor, "rejection_reason")
        row = await self._repo.reason(scope, code_key)
        if row is None:
            raise ApiError(404, "reason_not_found", "There is no such rejection reason")
        if row.name != name:
            await self._repo.rename_reason(row.uid, name, actor)
            await self._repo.log_change(
                "reason_code", row.uid, "update", {"name": row.name}, {"name": name}, actor=actor
            )
            await self._repo.commit()
            log.info(
                "rejection_reason_changed",
                scope=scope,
                code_key=code_key,
                user_id=str(actor),
                duration_ms=watch.ms,
            )
        return RejectionReason(scope=row.scope, code_key=row.code_key, name=name)

    async def core_fields(self) -> list[CoreDataField]:
        return [_field_out(f) for f in await self._repo.fields(list(OPPORTUNITY_FIELDS))]

    async def patch_field(
        self, actor: uuid.UUID, field_key: str, body: CoreDataFieldPatch
    ) -> CoreDataField:
        """Only the label, ``lockable`` and ``inherit`` of a field the start event carries."""
        watch = Stopwatch()
        await self._refuse_if_frozen(actor, "core_data_field")
        rows = await self._repo.fields([field_key]) if field_key in OPPORTUNITY_FIELDS else []
        if not rows:
            raise ApiError(404, "field_not_found", "There is no such core data field")
        row = rows[0]
        sent = body.model_dump(exclude_unset=True, exclude_none=True)
        before = {k: getattr(row, k) for k in sent}
        changes = {k: v for k, v in sent.items() if before[k] != v}
        if changes:
            await self._repo.update_field(row.uid, changes, actor)
            await self._repo.log_change(
                "data_field",
                row.uid,
                "update",
                {k: before[k] for k in changes},
                changes,
                actor=actor,
            )
            await self._repo.commit()
            log.info(
                "core_data_field_changed",
                field_key=field_key,
                changed=sorted(changes),
                user_id=str(actor),
                duration_ms=watch.ms,
            )
        return _field_out(await self._one_field(field_key))

    async def _one_field(self, field_key: str) -> FieldRow:
        [row] = await self._repo.fields([field_key])
        return row


def _reason_out(row: ReasonRow) -> RejectionReason:
    return RejectionReason(scope=row.scope, code_key=row.code_key, name=row.name)


def _field_out(row: FieldRow) -> CoreDataField:
    return CoreDataField(
        field_key=row.field_key,
        label=row.label,
        data_type=row.data_type,
        writer_role=row.writer_role,
        sensitivity=row.sensitivity,
        lockable=row.lockable,
        inherit=row.inherit,
    )


__all__ = ["OnboardingSettingsService", "utc_now"]
