"""The onboarding settings (MPL-1081 / MPL-1082): the one document the case service stores and
serves,
and that the workflow runner reads. One definition, so both sides parse the same classes.

The document is versioned by the case service (``config.onboarding_settings``). ``DEFAULTS`` is what
the
runner had in code before the settings existed: it is version 1 and what a reader uses when no
version can be read.

Pure data and pure checks only: nothing here touches a database, a clock or the network. The checks
that need the database (a field exists, a template exists) are the case service's.
"""

from __future__ import annotations

from collections.abc import Iterable
from datetime import datetime
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, field_validator

SNAKE_CASE = r"^[a-z0-9_]+$"
Key = Annotated[str, StringConstraints(pattern=SNAKE_CASE, max_length=60)]

# The fields the start event (E01, Salesforce opportunity) carries. Only these may be required when
# a case
# starts: anything else is collected later (intake, rules, integrations) and cannot be present when
# a case starts. These are also exactly the fields Sales can correct when one is missing (the
# ``record_values`` row of ``command_center.customer_data.corrected``). ``npi`` is not here: the
# start event carries it as an identifier, which ``value_present`` does not see.
OPPORTUNITY_FIELDS: tuple[str, ...] = (
    "legal_name",
    "address",
    "primary_contact_email",
    "specialty",
    "location_count",
)

# The lookup sources of the start checks (S02). ``dnb`` is stored and shown only: no adapter
# exists yet.
LOOKUP_SOURCES: tuple[str, ...] = ("lexisnexis", "hibcc", "npi", "dnb")
LookupSource = Literal["lexisnexis", "hibcc", "npi", "dnb"]

# Stable codes of a refusal (the 422 / 409 ``code`` of the case service).
RELEASE_CHECK_REQUIRED = "release_check_required"
LOOKUP_EXCEEDS_SEND_BUDGET = "lookup_exceeds_send_budget"
INTAKE_ONLY_FIELD = "intake_only_field"
UNKNOWN_FIELD = "unknown_field"
UNKNOWN_TEMPLATE = "unknown_template"

# The sections of the document, in order (a diff names them, a PATCH merges by them).
SECTIONS: tuple[str, ...] = (
    "required_fields",
    "lookups",
    "release_check",
    "notification_mappings",
)


class LookupSetting(BaseModel):
    """One lookup source: on or off, the time one try may take, how many tries, and the wait
    between tries."""

    model_config = ConfigDict(extra="forbid")

    enabled: bool = True
    timeout_seconds: float = Field(default=60.0, ge=1, le=120)
    max_attempts: int = Field(default=2, ge=1, le=5)
    backoff_seconds: int = Field(default=0, ge=0, le=300)

    def worst_case_seconds(self) -> float:
        """The longest this source can take: every try runs to its timeout, plus the waits."""
        return (
            self.max_attempts * self.timeout_seconds
            + (self.max_attempts - 1) * self.backoff_seconds
        )


class ReleaseCheck(BaseModel):
    """The release check: the Sales release and the contact email check both gate the release.
    Neither can be turned off (``release_check_required``): the flags exist so the setting is
    visible."""

    model_config = ConfigDict(extra="forbid")

    sales_release_required: bool = True
    contact_email_check: bool = True


def _default_lookups() -> dict[LookupSource, LookupSetting]:
    return {
        "lexisnexis": LookupSetting(),
        "hibcc": LookupSetting(),
        "npi": LookupSetting(),
        # Release 1: D&B is off, and has no adapter yet.
        "dnb": LookupSetting(enabled=False),
    }


class OnboardingSettings(BaseModel):
    model_config = ConfigDict(extra="forbid")

    required_fields: list[Key] = Field(
        default_factory=lambda: [
            "legal_name",
            "address",
            "primary_contact_email",
            "specialty",
            "location_count",
        ],
        min_length=1,
        max_length=50,
    )
    lookups: dict[LookupSource, LookupSetting] = Field(default_factory=_default_lookups)
    release_check: ReleaseCheck = Field(default_factory=ReleaseCheck)
    # logical template key (as the workflow's actions name it) -> template_key of
    # config.notification_template that sends instead
    notification_mappings: dict[Key, Key] = Field(default_factory=dict, max_length=100)

    @field_validator("lookups")
    @classmethod
    def _every_source(
        cls, value: dict[LookupSource, LookupSetting]
    ) -> dict[LookupSource, LookupSetting]:
        missing = [s for s in LOOKUP_SOURCES if s not in value]
        if missing:
            raise ValueError(f"every source needs a setting (missing: {', '.join(missing)})")
        return value

    @field_validator("required_fields")
    @classmethod
    def _unique(cls, value: list[str]) -> list[str]:
        if len(set(value)) != len(value):
            raise ValueError("a field is listed twice")
        return value


DEFAULTS = OnboardingSettings()
"""Version 1 (the application's defaults). Do not mutate: use ``defaults()`` for a copy."""


def defaults() -> OnboardingSettings:
    return DEFAULTS.model_copy(deep=True)


class Refusal(BaseModel):
    """One reason a document cannot be saved: a stable ``code`` and the NAMES involved (field keys,
    sources, template keys), never a value."""

    code: str
    names: list[str] = Field(default_factory=list)

    @property
    def message(self) -> str:
        what = {
            RELEASE_CHECK_REQUIRED: "The release check cannot be removed",
            LOOKUP_EXCEEDS_SEND_BUDGET: "A lookup can take longer than the send budget allows",
            INTAKE_ONLY_FIELD: "Fields collected only at intake cannot be required at case start",
            UNKNOWN_FIELD: "These fields are not known",
            UNKNOWN_TEMPLATE: "These notification templates do not exist",
        }.get(self.code, self.code)
        return f"{what}: {', '.join(self.names)}" if self.names else what


def refusals(settings: OnboardingSettings, *, max_lookup_budget_seconds: float) -> list[Refusal]:
    """The refusals that need no database: the release check stays on, and no enabled source can
    take longer than the budget (``max_attempts`` tries of ``timeout_seconds`` plus the waits).

    A disabled source is not called, so its numbers do not count."""
    out: list[Refusal] = []
    check = settings.release_check
    off = [
        name
        for name, on in (
            ("sales_release_required", check.sales_release_required),
            ("contact_email_check", check.contact_email_check),
        )
        if not on
    ]
    if off:
        out.append(Refusal(code=RELEASE_CHECK_REQUIRED, names=off))
    slow = [
        source
        for source, lookup in settings.lookups.items()
        if lookup.enabled and lookup.worst_case_seconds() > max_lookup_budget_seconds
    ]
    if slow:
        out.append(Refusal(code=LOOKUP_EXCEEDS_SEND_BUDGET, names=sorted(slow)))
    return out


def classify_required_fields(required: Iterable[str], known_fields: Iterable[str]) -> list[Refusal]:
    """The refusals for a required list, given the keys of ``config.data_field``.

    A key that is not a data field at all is ``unknown_field``. One that is a data field but is not
    carried by the start event (``OPPORTUNITY_FIELDS``) is ``intake_only_field``: it is collected
    from the customer later, or written by rules and integrations, so it would hold every case.
    """
    known = set(known_fields)
    unknown = sorted({k for k in required if k not in known})
    intake_only = sorted({k for k in required if k in known and k not in OPPORTUNITY_FIELDS})
    out: list[Refusal] = []
    if unknown:
        out.append(Refusal(code=UNKNOWN_FIELD, names=unknown))
    if intake_only:
        out.append(Refusal(code=INTAKE_ONLY_FIELD, names=intake_only))
    return out


def merge(base: OnboardingSettings, patch: OnboardingSettingsPatch) -> OnboardingSettings:
    """``base`` with the sections the patch names replaced. ``lookups`` merges by source and by
    field (a source the patch names changes only the fields it sends, the rest keep their stored
    values); every other section replaces the whole section, so a key is removed by sending the
    section without it."""
    data = base.model_dump()
    sent = patch.model_dump(exclude_unset=True)
    for section, value in sent.items():
        if section == "lookups":
            data["lookups"] = {
                **data["lookups"],
                **{
                    src: {**data["lookups"].get(src, {}), **sent_fields}
                    for src, sent_fields in value.items()
                },
            }
        else:
            data[section] = value
    return OnboardingSettings.model_validate(data)


def changed_sections(
    old: OnboardingSettings | dict[str, Any], new: OnboardingSettings | dict[str, Any]
) -> list[str]:
    """The names of the sections that differ (never the values)."""
    a = old.model_dump() if isinstance(old, OnboardingSettings) else old
    b = new.model_dump() if isinstance(new, OnboardingSettings) else new
    return [s for s in SECTIONS if a.get(s) != b.get(s)]


# ------------------------------------------------------------------ requests and responses
class OnboardingSettingsPatch(BaseModel):
    """PATCH body: the sections to change (see ``merge``). Nothing named means nothing changes."""

    model_config = ConfigDict(extra="forbid")

    required_fields: list[Key] | None = Field(default=None, min_length=1, max_length=50)
    lookups: dict[LookupSource, LookupSetting] | None = None
    release_check: ReleaseCheck | None = None
    notification_mappings: dict[Key, Key] | None = Field(default=None, max_length=100)


class CurrentSettings(BaseModel):
    """What the runner reads: the current version and its document."""

    version_no: int
    settings: OnboardingSettings


class SaveResult(BaseModel):
    """The outcome of a save. ``applied``: a new current version. ``held``: stored after the
    freeze date, not live until a second person releases it. ``unchanged``: identical to the
    current document, no version made."""

    state: Literal["applied", "held", "unchanged"]
    version_no: int
    unchanged: bool = False
    hold_reason: str | None = None
    changed_sections: list[str] = Field(default_factory=list)


class VersionOut(BaseModel):
    version_no: int
    status: Literal["current", "superseded", "held", "rejected"]
    settings: OnboardingSettings
    created_by: str
    created_at: datetime
    decided_by: str | None = None
    decided_at: datetime | None = None
    hold_reason: str | None = None
    decision_reason: str | None = None


class HistoryEntry(BaseModel):
    version_no: int
    status: Literal["current", "superseded", "held", "rejected"]
    created_by: str
    created_at: datetime
    decided_by: str | None = None
    decided_at: datetime | None = None
    hold_reason: str | None = None
    decision_reason: str | None = None
    # the sections that differ from the version before this one (names only)
    changed_sections: list[str] = Field(default_factory=list)


class ChangeLogEntry(BaseModel):
    table_name: str
    row_uid: str
    action: str
    reason: str | None = None
    created_by: str
    created_at: datetime
    old_values: Any = None
    new_values: Any = None


class HistoryOut(BaseModel):
    versions: list[HistoryEntry]
    limit: int
    offset: int
    log: list[ChangeLogEntry] | None = None


class RejectionReason(BaseModel):
    scope: Literal["cancel", "hold"]
    code_key: Key
    name: str


class RejectionReasonNew(BaseModel):
    model_config = ConfigDict(extra="forbid")

    scope: Literal["cancel", "hold"]
    code_key: Key
    name: str = Field(min_length=1, max_length=200)


class RejectionReasonPatch(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=200)


class CoreDataField(BaseModel):
    field_key: str
    label: str
    data_type: str
    writer_role: str
    sensitivity: str
    lockable: bool
    inherit: bool


class CoreDataFieldPatch(BaseModel):
    """The only editable parts of a field. Its key, type, writer and sensitivity are not."""

    model_config = ConfigDict(extra="forbid")

    label: str | None = Field(default=None, min_length=1, max_length=200)
    lockable: bool | None = None
    inherit: bool | None = None


class WorkflowVersionOut(BaseModel):
    """The workflow a customer type starts on (read only here: it changes by publishing in the
    Configurator)."""

    customer_type: str
    workflow_key: str | None = None
    version_no: int | None = None


class HeldOut(BaseModel):
    version_no: int
    created_by: str
    created_at: datetime
    hold_reason: str | None = None
    changed_sections: list[str] = Field(default_factory=list)


class RejectBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    reason: str = Field(min_length=1, max_length=500)


class OnboardingSettingsOverview(BaseModel):
    """Everything the onboarding settings can change, in one read."""

    version_no: int
    state: Literal["current"] = "current"
    settings: OnboardingSettings
    freeze_from: str | None = None
    frozen: bool
    held: list[HeldOut]
    rejection_reasons: list[RejectionReason]
    core_data_fields: list[CoreDataField]
    workflow_versions: list[WorkflowVersionOut]
