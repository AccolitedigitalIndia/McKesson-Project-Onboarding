"""The onboarding settings without a database: the document and its refusals (``shared_api``), and
the
service's rules (freeze, hold, release, merge) with the repository replaced by a fake."""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from typing import Any

import pytest
from pydantic import ValidationError
from shared_api.onboarding_settings import (
    DEFAULTS,
    LOOKUP_SOURCES,
    OPPORTUNITY_FIELDS,
    CoreDataFieldPatch,
    LookupSetting,
    OnboardingSettings,
    OnboardingSettingsPatch,
    RejectionReasonNew,
    ReleaseCheck,
    changed_sections,
    classify_required_fields,
    defaults,
    merge,
    refusals,
)

from app.errors import ApiError
from app.onboarding_settings_repository import FieldRow, ReasonRow, VersionRow
from app.onboarding_settings_service import OnboardingSettingsService

BUDGET = 135
AUTHOR = uuid.uuid4()
OTHER = uuid.uuid4()


# ------------------------------------------------------------------ the document
def test_the_defaults_are_the_release_1_settings() -> None:
    d = defaults()
    assert d.required_fields == [
        "legal_name",
        "address",
        "primary_contact_email",
        "specialty",
        "location_count",
    ]
    assert set(d.lookups) == set(LOOKUP_SOURCES)
    assert [s for s, v in d.lookups.items() if not v.enabled] == ["dnb"]  # D&B off for Release 1
    assert d.release_check == ReleaseCheck(sales_release_required=True, contact_email_check=True)
    assert d.notification_mappings == {}
    assert not refusals(d, max_lookup_budget_seconds=BUDGET)  # the defaults fit the budget
    assert defaults() is not DEFAULTS  # a copy: the shared default is never mutated


def test_the_document_is_checked_for_shape() -> None:
    bad: list[dict[str, Any]] = [
        {"required_fields": []},
        {"required_fields": ["legal_name", "legal_name"]},
        {"required_fields": ["Legal Name"]},
        {"lookups": {"lexisnexis": {"enabled": True}}},  # every source needs a setting
        {"lookups": {**defaults().model_dump()["lookups"], "other": {"enabled": True}}},
        {"release_check": {"sales_release_required": True, "other": True}},
        {"notification_mappings": {"Bad Key": "x"}},
        {"surprise": 1},
    ]
    for payload in bad:
        with pytest.raises(ValidationError):
            OnboardingSettings.model_validate(payload)


@pytest.mark.parametrize(
    "value",
    [
        {"timeout_seconds": 0.5},
        {"timeout_seconds": 121},
        {"max_attempts": 0},
        {"max_attempts": 6},
        {"backoff_seconds": -1},
        {"backoff_seconds": 301},
        {"enabled": "maybe"},
    ],
)
def test_a_lookup_setting_has_ranges(value: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        LookupSetting.model_validate(value)


def test_removing_the_release_check_is_refused_naming_the_flag() -> None:
    both = OnboardingSettings(
        release_check=ReleaseCheck(sales_release_required=False, contact_email_check=False)
    )
    [refused] = refusals(both, max_lookup_budget_seconds=BUDGET)
    assert refused.code == "release_check_required"
    assert refused.names == ["sales_release_required", "contact_email_check"]
    one = OnboardingSettings(release_check=ReleaseCheck(contact_email_check=False))
    [refused] = refusals(one, max_lookup_budget_seconds=BUDGET)
    assert refused.names == ["contact_email_check"]


def test_a_lookup_that_can_outlast_the_send_budget_is_refused_by_source() -> None:
    slow = LookupSetting(timeout_seconds=100, max_attempts=2, backoff_seconds=0)  # 200 s
    exact = LookupSetting(timeout_seconds=65, max_attempts=2, backoff_seconds=5)  # 135 s
    settings = OnboardingSettings(lookups={**defaults().lookups, "hibcc": slow, "npi": exact})
    [refused] = refusals(settings, max_lookup_budget_seconds=BUDGET)
    assert (refused.code, refused.names) == ("lookup_exceeds_send_budget", ["hibcc"])
    # a disabled source is never called, so its numbers do not count
    off = OnboardingSettings(
        lookups={**defaults().lookups, "dnb": slow.model_copy(update={"enabled": False})}
    )
    assert not refusals(off, max_lookup_budget_seconds=BUDGET)
    # the wait between tries counts
    waits = LookupSetting(timeout_seconds=60, max_attempts=2, backoff_seconds=30)  # 150 s
    assert waits.worst_case_seconds() == 150


def test_intake_only_and_unknown_fields_are_told_apart() -> None:
    known = {*OPPORTUNITY_FIELDS, "dea_number", "ship_to_confirmed"}  # data_field keys
    assert not classify_required_fields(["legal_name", "specialty"], known)
    [intake] = classify_required_fields(["legal_name", "dea_number", "ship_to_confirmed"], known)
    assert (intake.code, intake.names) == ("intake_only_field", ["dea_number", "ship_to_confirmed"])
    [unknown] = classify_required_fields(["legal_name", "no_such_field"], known)
    assert (unknown.code, unknown.names) == ("unknown_field", ["no_such_field"])
    both = classify_required_fields(["dea_number", "no_such_field"], known)
    assert [r.code for r in both] == ["unknown_field", "intake_only_field"]
    # a start-event field that is missing from data_field is unknown, not silently allowed
    [missing] = classify_required_fields(["specialty"], known - {"specialty"})
    assert missing.code == "unknown_field"


def test_the_message_names_fields_and_never_values() -> None:
    [refused] = classify_required_fields(["dea_number"], {"dea_number"})
    assert refused.message == (
        "Fields collected only at intake cannot be required at case start: dea_number"
    )


def test_a_patch_replaces_the_sections_it_names_and_merges_lookups_by_source() -> None:
    base = defaults()
    patch = OnboardingSettingsPatch(
        required_fields=["legal_name"],
        lookups={"dnb": LookupSetting(enabled=True)},
    )
    merged = merge(base, patch)
    assert merged.required_fields == ["legal_name"]
    assert merged.lookups["dnb"].enabled is True
    assert merged.lookups["npi"] == base.lookups["npi"]  # the sources not named stay
    assert merged.release_check == base.release_check
    assert changed_sections(base, merged) == ["required_fields", "lookups"]
    assert base.required_fields != ["legal_name"]  # the base is not changed
    # a mapping is removed by sending the section without it
    with_map = merge(base, OnboardingSettingsPatch(notification_mappings={"a": "b"}))
    assert (
        merge(with_map, OnboardingSettingsPatch(notification_mappings={})).notification_mappings
        == {}
    )
    # nothing named, nothing changed
    assert changed_sections(base, merge(base, OnboardingSettingsPatch())) == []
    with pytest.raises(ValidationError):
        OnboardingSettingsPatch.model_validate({"surprise": 1})
    with pytest.raises(ValidationError):  # the merged document must be valid too
        merge(base, OnboardingSettingsPatch(required_fields=["a", "a"]))


def test_the_editable_parts_of_a_core_field_are_three() -> None:
    assert set(CoreDataFieldPatch.model_fields) == {"label", "lockable", "inherit"}
    with pytest.raises(ValidationError):
        CoreDataFieldPatch.model_validate({"data_type": "text"})
    with pytest.raises(ValidationError):
        RejectionReasonNew.model_validate({"scope": "other", "code_key": "x", "name": "y"})


# ------------------------------------------------------------------ the service, with a fake
@dataclass
class FakeRepo:
    """The repository's behaviour in memory (one list of versions, the lock a no-op)."""

    versions: list[VersionRow] = field(default_factory=list)
    freeze: str | None = "2027-02-03"
    data_fields: set[str] = field(default_factory=lambda: {*OPPORTUNITY_FIELDS, "dea_number"})
    templates: set[str] = field(default_factory=lambda: {"welcome_v2"})
    reasons_: list[ReasonRow] = field(default_factory=list)
    fields_: list[FieldRow] = field(default_factory=list)
    logged: list[tuple[str, str]] = field(default_factory=list)
    commits: int = 0

    def __post_init__(self) -> None:
        if not self.versions:
            self.versions.append(self.row(1, "current", defaults().model_dump(mode="json")))

    @staticmethod
    def row(no: int, status: str, settings: dict[str, Any], by: uuid.UUID = AUTHOR) -> VersionRow:
        return VersionRow(
            uid=uuid.uuid4(),
            version_no=no,
            settings=settings,
            status=status,
            created_by=by,
            created_at=datetime(2027, 1, 1, tzinfo=UTC),
            decided_by=None,
            decided_at=None,
            hold_reason="after_freeze" if status == "held" else None,
            decision_reason=None,
        )

    def _set(self, uid: uuid.UUID, **changes: Any) -> None:
        self.versions = [replace(v, **changes) if v.uid == uid else v for v in self.versions]

    async def commit(self) -> None:
        self.commits += 1

    async def lock(self) -> None:
        return None

    async def current(self) -> VersionRow | None:
        return next((v for v in self.versions if v.status == "current"), None)

    async def version(self, n: int) -> VersionRow | None:
        return next((v for v in self.versions if v.version_no == n), None)

    async def next_version_no(self) -> int:
        return max((v.version_no for v in self.versions), default=0) + 1

    async def insert_version(
        self, n: int, settings: dict[str, Any], *, status: str, hold_reason: str | None,
        actor: uuid.UUID, base_version_no: int | None = None,
    ) -> VersionRow:  # fmt: skip
        row = replace(
            self.row(n, status, settings, actor),
            hold_reason=hold_reason,
            base_version_no=base_version_no,
        )
        self.versions.append(row)
        return row

    async def supersede(self, uid: uuid.UUID, actor: uuid.UUID) -> None:
        self._set(uid, status="superseded")

    async def make_current(self, uid: uuid.UUID, actor: uuid.UUID) -> None:
        self._set(uid, status="current", decided_by=actor)

    async def reject(self, uid: uuid.UUID, actor: uuid.UUID, reason: str) -> None:
        self._set(uid, status="rejected", decided_by=actor, decision_reason=reason)

    async def held(self, *, older_than: int | None = None) -> list[VersionRow]:
        return [
            v
            for v in self.versions
            if v.status == "held" and (older_than is None or v.version_no < older_than)
        ]

    async def log_change(
        self, table: str, row_uid: uuid.UUID, action: str, *a: Any, **k: Any
    ) -> None:
        self.logged.append((table, action))

    async def freeze_from(self) -> str | None:
        return self.freeze

    async def data_field_keys(self, keys: list[str]) -> set[str]:
        return self.data_fields & set(keys)

    async def template_keys(self, keys: list[str]) -> set[str]:
        return self.templates & set(keys)

    async def reasons(self) -> list[ReasonRow]:
        return self.reasons_

    async def reason(self, scope: str, code_key: str) -> ReasonRow | None:
        return next((r for r in self.reasons_ if (r.scope, r.code_key) == (scope, code_key)), None)

    async def insert_reason(
        self, scope: str, key: str, name: str, actor: uuid.UUID
    ) -> ReasonRow | None:
        if await self.reason(scope, key):
            return None
        row = ReasonRow(uuid.uuid4(), scope, key, name)
        self.reasons_.append(row)
        return row

    async def fields(self, keys: list[str]) -> list[FieldRow]:
        return [f for f in self.fields_ if f.field_key in keys]


def service(repo: FakeRepo, *, now: datetime) -> OnboardingSettingsService:
    return OnboardingSettingsService(repo, max_lookup_budget_seconds=BUDGET, now=lambda: now)  # type: ignore[arg-type]


BEFORE = datetime(2027, 2, 2, 23, 59, 59, tzinfo=UTC)
AFTER = datetime(2027, 2, 3, 0, 0, 0, tzinfo=UTC)


async def test_before_the_freeze_a_save_is_applied_and_the_old_version_superseded() -> None:
    repo = FakeRepo()
    s = replace_required(defaults(), ["legal_name", "address"])
    result = await service(repo, now=BEFORE).save(AUTHOR, s)
    assert (result.state, result.version_no, result.changed_sections) == (
        "applied",
        2,
        ["required_fields"],
    )
    assert [(v.version_no, v.status) for v in repo.versions] == [(1, "superseded"), (2, "current")]
    assert repo.commits == 1
    current = await service(repo, now=BEFORE).current()
    assert (current.version_no, current.settings.required_fields) == (2, ["legal_name", "address"])


async def test_from_the_first_instant_of_the_freeze_date_a_save_is_held() -> None:
    repo = FakeRepo()
    s = replace_required(defaults(), ["legal_name"])
    result = await service(repo, now=AFTER).save(AUTHOR, s)
    assert (result.state, result.hold_reason, result.version_no) == ("held", "after_freeze", 2)
    assert [(v.version_no, v.status) for v in repo.versions] == [(1, "current"), (2, "held")]
    # the current document did not change
    assert (await service(repo, now=AFTER).current()).settings == defaults()
    # a time zone does not move the day: 23:30 in UTC-5 on Feb 2 is already Feb 3 in UTC
    west = datetime.fromisoformat("2027-02-02T23:30:00-05:00")
    repo2 = FakeRepo()
    assert (await service(repo2, now=west).save(AUTHOR, s)).state == "held"


async def test_a_missing_freeze_parameter_uses_the_default_date_and_an_unreadable_one_holds() -> (
    None
):
    s = replace_required(defaults(), ["legal_name"])
    assert (await service(FakeRepo(freeze=None), now=AFTER).save(AUTHOR, s)).state == "held"
    assert (await service(FakeRepo(freeze=None), now=BEFORE).save(AUTHOR, s)).state == "applied"
    assert (await service(FakeRepo(freeze="soon"), now=BEFORE).save(AUTHOR, s)).state == "held"


async def test_the_same_document_makes_no_version() -> None:
    repo = FakeRepo()
    result = await service(repo, now=AFTER).save(AUTHOR, defaults())  # even when frozen
    assert (result.state, result.unchanged, result.version_no) == ("unchanged", True, 1)
    assert len(repo.versions) == 1


async def test_a_conditional_save_refuses_when_the_version_moved() -> None:
    repo = FakeRepo()
    s = replace_required(defaults(), ["legal_name"])
    with pytest.raises(ApiError) as caught:
        await service(repo, now=BEFORE).save(AUTHOR, s, base_version_no=7)
    assert (caught.value.status_code, caught.value.code) == (409, "conflict")
    assert len(repo.versions) == 1
    assert (await service(repo, now=BEFORE).save(AUTHOR, s, base_version_no=1)).version_no == 2


async def test_refusals_are_422_with_their_code_and_nothing_is_written() -> None:
    repo = FakeRepo()
    svc = service(repo, now=BEFORE)
    cases: list[tuple[OnboardingSettings, str]] = [
        (replace_required(defaults(), ["legal_name", "dea_number"]), "intake_only_field"),
        (replace_required(defaults(), ["legal_name", "ghost"]), "unknown_field"),
        (
            defaults().model_copy(
                update={"release_check": ReleaseCheck(contact_email_check=False)}
            ),
            "release_check_required",
        ),
        (
            defaults().model_copy(update={"notification_mappings": {"welcome": "missing_tpl"}}),
            "unknown_template",
        ),
        (
            defaults().model_copy(
                update={
                    "lookups": {
                        **defaults().lookups,
                        "npi": LookupSetting(timeout_seconds=120, max_attempts=2),
                    }
                }
            ),
            "lookup_exceeds_send_budget",
        ),
    ]
    for settings, code in cases:
        with pytest.raises(ApiError) as caught:
            await svc.save(AUTHOR, settings)
        assert (caught.value.status_code, caught.value.code) == (422, code)
    assert len(repo.versions) == 1 and repo.commits == 0
    ok = defaults().model_copy(update={"notification_mappings": {"welcome": "welcome_v2"}})
    assert (await svc.save(AUTHOR, ok)).state == "applied"


async def test_a_held_version_is_released_by_another_person_and_rejects_the_older_held() -> None:
    repo = FakeRepo()
    svc = service(repo, now=AFTER)
    await svc.save(AUTHOR, replace_required(defaults(), ["legal_name"]))  # v2 held
    await svc.save(AUTHOR, replace_required(defaults(), ["legal_name", "specialty"]))  # v3 held
    with pytest.raises(ApiError) as caught:
        await svc.release(AUTHOR, 3)
    assert (caught.value.status_code, caught.value.code) == (409, "same_person")
    assert (await repo.version(3)).status == "held"  # type: ignore[union-attr]
    released = await svc.release(OTHER, 3)
    assert (released.state, released.version_no) == ("applied", 3)
    assert {v.version_no: v.status for v in repo.versions} == {
        1: "superseded",
        2: "rejected",
        3: "current",
    }
    assert (await repo.version(2)).decision_reason == "superseded"  # type: ignore[union-attr]
    with pytest.raises(ApiError) as again:
        await svc.release(OTHER, 3)
    assert again.value.code == "not_held"
    with pytest.raises(ApiError) as missing:
        await svc.release(OTHER, 99)
    assert (missing.value.status_code, missing.value.code) == (404, "version_not_found")


async def test_releasing_a_held_version_saved_on_an_older_current_is_refused() -> None:
    repo = FakeRepo()
    svc = service(repo, now=AFTER)
    await svc.save(AUTHOR, replace_required(defaults(), ["legal_name"]))  # v2 held on v1
    await svc.save(
        AUTHOR, replace_required(defaults(), ["legal_name", "specialty"])
    )  # v3 held on v1
    assert [v.base_version_no for v in repo.versions if v.status == "held"] == [1, 1]
    await svc.release(OTHER, 2)  # v2 current; v3 is newer, so it stays held
    with pytest.raises(ApiError) as caught:
        await svc.release(OTHER, 3)  # v3 is a copy of v1: it would undo v2's change
    assert (caught.value.status_code, caught.value.code) == (409, "base_changed")
    assert {v.version_no: v.status for v in repo.versions} == {
        1: "superseded",
        2: "current",
        3: "held",
    }
    await svc.reject(OTHER, 3, "saved before v2")  # the way out: reject it and save again
    assert (await repo.version(3)).status == "rejected"  # type: ignore[union-attr]


async def test_a_held_version_that_is_no_longer_valid_is_not_released() -> None:
    repo = FakeRepo()
    svc = service(repo, now=AFTER)
    await svc.save(AUTHOR, replace_required(defaults(), ["legal_name"]))
    repo.data_fields.discard("legal_name")  # the field was removed from data_field meanwhile
    with pytest.raises(ApiError) as caught:
        await svc.release(OTHER, 2)
    assert caught.value.code == "unknown_field"
    assert (await repo.version(2)).status == "held"  # type: ignore[union-attr]


async def test_a_held_version_is_rejected_with_a_reason() -> None:
    repo = FakeRepo()
    svc = service(repo, now=AFTER)
    await svc.save(AUTHOR, replace_required(defaults(), ["legal_name"]))
    out = await svc.reject(OTHER, 2, "not needed")
    assert (out.status, out.decision_reason) == ("rejected", "not needed")
    with pytest.raises(ApiError) as caught:
        await svc.reject(OTHER, 2, "again")
    assert caught.value.code == "not_held"
    with pytest.raises(ApiError) as current:
        await svc.reject(OTHER, 1, "x")  # the current version is not held
    assert current.value.code == "not_held"


async def test_a_stored_document_that_no_longer_parses_serves_the_defaults() -> None:
    repo = FakeRepo(versions=[FakeRepo.row(4, "current", {"required_fields": "oops"})])
    current = await service(repo, now=BEFORE).current()
    assert (current.version_no, current.settings) == (4, defaults())


async def test_no_current_row_serves_the_defaults_as_version_0() -> None:
    repo = FakeRepo()
    repo.versions = [FakeRepo.row(1, "rejected", {})]
    current = await service(repo, now=BEFORE).current()
    assert (current.version_no, current.settings) == (0, defaults())


async def test_after_the_freeze_the_unversioned_settings_are_refused_as_frozen() -> None:
    repo = FakeRepo()
    svc = service(repo, now=AFTER)
    with pytest.raises(ApiError) as reason:
        await svc.add_reason(AUTHOR, RejectionReasonNew(scope="hold", code_key="x", name="X"))
    assert (reason.value.status_code, reason.value.code) == (409, "frozen")
    with pytest.raises(ApiError) as renamed:
        await svc.rename_reason(AUTHOR, "hold", "x", "Y")
    assert renamed.value.code == "frozen"
    with pytest.raises(ApiError) as patched:
        await svc.patch_field(AUTHOR, "legal_name", CoreDataFieldPatch(label="Name"))
    assert patched.value.code == "frozen"
    before = service(repo, now=BEFORE)
    added = await before.add_reason(
        AUTHOR, RejectionReasonNew(scope="hold", code_key="x", name="X")
    )
    assert added.code_key == "x"
    with pytest.raises(ApiError) as dup:
        await before.add_reason(AUTHOR, RejectionReasonNew(scope="hold", code_key="x", name="X"))
    assert (dup.value.status_code, dup.value.code) == (409, "already_exists")
    with pytest.raises(ApiError) as other:  # not a field the start event carries
        await before.patch_field(AUTHOR, "dea_number", CoreDataFieldPatch(label="DEA"))
    assert (other.value.status_code, other.value.code) == (404, "field_not_found")


def replace_required(settings: OnboardingSettings, required: list[str]) -> OnboardingSettings:
    return settings.model_copy(update={"required_fields": required})
