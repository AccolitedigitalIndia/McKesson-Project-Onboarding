"""Request and response bodies. Field names only are echoed back on a refusal (never values)."""

from __future__ import annotations

import json
import uuid
from collections.abc import Callable
from typing import Annotated, Any, Self

from mckesson_db.workflow_constants import TenantIdStatus, TenantIdType, ValueSource
from pydantic import (
    AfterValidator,
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    model_validator,
)


def _small(limit: int) -> Callable[[Any], Any]:
    """A validator: the value, serialised as JSON, is at most ``limit`` characters."""

    def check(value: Any) -> Any:
        if len(json.dumps(value, default=str)) > limit:
            raise ValueError(f"too large (more than {limit} characters)")
        return value

    return check


KEY = r"^[a-z0-9_]+$"
Key = Annotated[str, StringConstraints(pattern=KEY, max_length=60)]


class CaseCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    tenant_uid: uuid.UUID
    opportunity_id: Annotated[str, StringConstraints(min_length=1, max_length=100)]
    customer_type: Key


class CaseOut(BaseModel):
    case_uid: uuid.UUID
    tenant_uid: uuid.UUID
    created: bool


class CaseRefOut(BaseModel):
    case_uid: uuid.UUID
    tenant_uid: uuid.UUID


class CaseSummary(BaseModel):
    case_uid: uuid.UUID
    tenant_uid: uuid.UUID
    opportunity_id: str
    primary_user_uid: uuid.UUID | None
    status: str


class PrimaryUserPut(BaseModel):
    model_config = ConfigDict(extra="forbid")

    user_uid: uuid.UUID


class AccountIn(BaseModel):
    """An account of the onboarding: the parent (``parent`` left out), or a child site under it."""

    model_config = ConfigDict(extra="forbid")

    key: Key
    name: str = Field(min_length=1, max_length=200)
    parent: Key | None = None  # the parent's key
    salesforce_id: str | None = Field(default=None, min_length=1, max_length=100)
    # What the site brings itself: its own site-level values, kept against its account.
    # An address has a handful of short parts (line1, city, state, zip...): 20 keys is generous,
    # and the serialised form is held to 4 KB (see ``_small``), far above a real address.
    address: Annotated[dict[str, Any], AfterValidator(_small(4096))] | None = Field(
        default=None, max_length=20
    )
    dea_number: str | None = Field(default=None, min_length=1, max_length=40)
    license_state: str | None = Field(default=None, min_length=1, max_length=40)
    license_type: str | None = Field(default=None, min_length=1, max_length=60)


class AccountsPut(BaseModel):
    model_config = ConfigDict(extra="forbid")

    accounts: list[AccountIn] = Field(min_length=1, max_length=200)
    # the system the values of the sites come from (the event's source system)
    source_system: Key = "salesforce"

    @model_validator(mode="after")
    def _shape(self) -> Self:
        keys = [a.key for a in self.accounts]
        if len(set(keys)) != len(keys):
            raise ValueError("account keys must be different")
        ids = [a.salesforce_id for a in self.accounts if a.salesforce_id]
        if len(set(ids)) != len(ids):
            raise ValueError("two accounts cannot have the same salesforce_id")
        parents = [a for a in self.accounts if a.parent is None]
        if len(parents) != 1:
            raise ValueError("the accounts have exactly one parent account (no parent key)")
        for a in self.accounts:
            if a.parent is not None and a.parent != parents[0].key:
                raise ValueError("a child site's parent is the parent account")
        return self


class AccountsOut(BaseModel):
    accounts_created: int
    accounts: int


class StartValuesPut(BaseModel):
    """The values a start event carries. A baseline write: a field that has a value is left."""

    model_config = ConfigDict(extra="forbid")

    # At most 200 fields (the data-field catalogue is smaller), and 64 KB serialised in all: one
    # call cannot write a huge ``value_json`` (a real value is a short text, an address or a list).
    values: Annotated[
        dict[Annotated[str, StringConstraints(pattern=KEY)], Any], AfterValidator(_small(65536))
    ] = Field(max_length=200)
    source: ValueSource = ValueSource.SALES
    source_system: Key = "salesforce"


class ValuesOut(BaseModel):
    values_recorded: int


class IdentifiersPut(BaseModel):
    """The numbers a start event gives for the customer (the NPI only on this route)."""

    model_config = ConfigDict(extra="forbid")

    identifiers: dict[
        str, Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]
    ]
    source_system: Key = "salesforce"
    status: TenantIdStatus = TenantIdStatus.UNVERIFIED

    @model_validator(mode="after")
    def _known_types(self) -> Self:
        known = {t.value for t in TenantIdType}
        unknown = sorted(k for k in self.identifiers if k not in known)
        if unknown:
            raise ValueError(f"identifiers must be of a known type: {', '.join(unknown)}")
        return self


class IdentifiersOut(BaseModel):
    identifiers_recorded: int


class ExternalRefPut(BaseModel):
    """The id the opportunity has in another system, so later events from it find the case."""

    model_config = ConfigDict(extra="forbid")

    system: Key
    id: Annotated[str, StringConstraints(min_length=1, max_length=100)]


class ValidateIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    required_values: list[Key] = Field(default_factory=list, max_length=50)
    required_identifiers: list[Key] = Field(default_factory=list, max_length=10)


class ValidateOut(BaseModel):
    problems: list[str]


class OwnerPut(BaseModel):
    """The specialist the case is given to. The runner has already checked, with user-service, that
    the user may own it; this route keeps only the integrity check (an active staff user)."""

    model_config = ConfigDict(extra="forbid")

    user_uid: uuid.UUID


class OwnerOut(BaseModel):
    case_uid: uuid.UUID
    owner_user_uid: uuid.UUID
    previous_owner_user_uid: uuid.UUID | None
