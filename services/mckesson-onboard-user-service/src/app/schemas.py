"""Request and response bodies. Rules that the database enforces are not repeated here."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Annotated, Literal, Self

from mckesson_db import PROVIDER_SOLUTIONS_TENANT_UID
from mckesson_db.constants import OktaStatusEventOutcome, UserStatus, UserType
from pydantic import (
    AwareDatetime,
    BaseModel,
    ConfigDict,
    EmailStr,
    Field,
    StringConstraints,
    computed_field,
    model_validator,
)

DisplayName = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
Email = Annotated[EmailStr, StringConstraints(strip_whitespace=True, max_length=320)]


TenantCode = Annotated[str, StringConstraints(pattern=r"^[A-Z][A-Z0-9_]{1,24}$")]


TenantName = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]


class TenantCreate(BaseModel):
    """Make a customer tenant (external) with this code and name; a repeat finds the one made."""

    model_config = ConfigDict(extra="forbid")

    tenant_code: TenantCode
    name: TenantName


class TenantOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    uid: uuid.UUID
    tenant_code: str
    tenant_type: str
    name: str
    status: str
    # True when this call made the tenant, False when it already existed (nothing was changed).
    created: bool = False


class TenantList(BaseModel):
    """Tenants by uid (a batch read). A uid no tenant has is left out."""

    items: list[TenantOut]


class UserCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    user_type: UserType
    # An external user names its tenant by uid OR by code (exactly one); the repository resolves
    # the code. An internal user takes neither and is placed on the Provider Solutions tenant.
    tenant_uid: uuid.UUID | None = None
    tenant_code: TenantCode | None = None
    # Stored on user_addon_info, so only an external user can be primary.
    is_primary: bool = False
    email: Email
    display_name: DisplayName
    # Optional starting status: `invited` (an external user whose invitation was just sent),
    # `pending_approval` (recorded, not invited: the workflow runner) or `active` (the default).
    # `disabled` is not a starting state.
    status: UserStatus | None = None

    @model_validator(mode="after")
    def _starting_status(self) -> Self:
        if self.status is UserStatus.DISABLED:
            raise ValueError("status cannot be disabled when creating a user")
        if self.status is UserStatus.INVITED and self.user_type is not UserType.EXTERNAL:
            raise ValueError("only an external user can be invited")
        return self

    @model_validator(mode="after")
    def _tenant(self) -> Self:
        if self.tenant_uid is not None and self.tenant_code is not None:
            raise ValueError("send tenant_uid or tenant_code, not both")
        if self.user_type is UserType.EXTERNAL:
            if self.tenant_uid is None and self.tenant_code is None:
                raise ValueError("tenant_uid or tenant_code is required for an external user")
        else:
            if self.tenant_code is not None:
                raise ValueError("tenant_code is only for an external user")
            if self.is_primary:
                raise ValueError("only an external user can be primary")
            if self.tenant_uid is None:
                # TODO: phase 1 has one internal group that owns cases and holds the staff. Make the
                # default tenant of new staff configurable when more internal tenants are in use.
                self.tenant_uid = PROVIDER_SOLUTIONS_TENANT_UID
        return self


class UserUpdate(BaseModel):
    """Only these three fields can change. tenant_uid and user_type are rejected (extra=forbid);
    tenants change through POST and DELETE /users/{uid}/tenants."""

    model_config = ConfigDict(extra="forbid")

    display_name: DisplayName | None = None
    email: Email | None = None
    status: UserStatus | None = None

    @model_validator(mode="after")
    def _not_empty(self) -> Self:
        if not self.model_fields_set:
            raise ValueError("at least one of display_name, email, status is required")
        if any(getattr(self, name) is None for name in self.model_fields_set):
            raise ValueError("display_name, email and status cannot be null")
        return self


class OktaDetailsUpdate(BaseModel):
    """What the invitation-service learns from Okta. Only the fields sent are changed."""

    model_config = ConfigDict(extra="forbid")

    okta_user_id: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)] | None = (
        None
    )
    okta_status: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)] | None = (
        None
    )
    okta_created_at: datetime | None = None

    @model_validator(mode="after")
    def _not_empty(self) -> Self:
        if not self.model_fields_set:
            raise ValueError("at least one of okta_user_id, okta_status, okta_created_at")
        if any(getattr(self, name) is None for name in self.model_fields_set):
            raise ValueError("okta_user_id, okta_status and okta_created_at cannot be null")
        return self


class DisplayNameOut(BaseModel):
    uid: uuid.UUID
    display_name: str


class DisplayNameList(BaseModel):
    items: list[DisplayNameOut]


class BouncedInvitationOut(BaseModel):
    """A contact whose invitation bounce is on record and not cleared: what the workflow runner
    needs to give the bounce to the cases that wait on it (ids and times, never an address)."""

    user_uid: uuid.UUID
    okta_event_id: str
    bounced_at: datetime
    is_primary: bool
    tenant_uids: list[uuid.UUID]


class BouncedInvitationList(BaseModel):
    items: list[BouncedInvitationOut]


class ContactMembershipOut(BaseModel):
    """Which customers a contact belongs to and whether they are the primary contact: the one thing
    the workflow runner asks about a person it knows only by id (to find the cases that wait on
    their invitation)."""

    user_uid: uuid.UUID
    status: str
    is_primary: bool
    tenant_uids: list[uuid.UUID]


class InvitationBounceCreate(BaseModel):
    """A bounced invitation email Okta reported (bff-customer's Okta event hook sends it).

    Okta names the bounced address, not the Okta user, so the person is found by email.
    """

    model_config = ConfigDict(extra="forbid")

    email: Email
    okta_event_id: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]
    # Okta's `published` time of the event, with its timezone (a naive time is a 422); the time of
    # the call when Okta did not send one.
    occurred_at: AwareDatetime | None = None


class AddonInfoOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    okta_login: str
    okta_user_id: str | None
    okta_status: str | None
    okta_created_at: datetime | None
    okta_activated_at: datetime | None
    sync_state: str
    last_synced_at: datetime | None
    is_primary: bool
    invitation_bounced_at: datetime | None = None
    invitation_bounce_event_id: str | None = None


class TenantLinkOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    tenant_uid: uuid.UUID
    created_at: datetime


class TenantLinkCreate(BaseModel):
    """The tenant to add: by uid OR by tenant code (exactly one)."""

    model_config = ConfigDict(extra="forbid")

    tenant_uid: uuid.UUID | None = None
    tenant_code: TenantCode | None = None
    # Create the customer tenant when no tenant has this code (needs `tenant_code`).
    create_tenant: bool = False
    # The name of a tenant this call creates (default: its code). Ignored for a tenant that exists.
    tenant_name: TenantName | None = None

    @model_validator(mode="after")
    def _one_tenant(self) -> Self:
        if (self.tenant_uid is None) == (self.tenant_code is None):
            raise ValueError("send exactly one of tenant_uid or tenant_code")
        if self.create_tenant and self.tenant_code is None:
            raise ValueError("create_tenant needs a tenant_code")
        return self


class UserOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    uid: uuid.UUID
    user_type: str
    email: str
    display_name: str
    status: str
    last_login_at: datetime | None
    created_at: datetime
    updated_at: datetime
    created_by: uuid.UUID | None
    updated_by: uuid.UUID | None
    addon_info: AddonInfoOut | None
    # Read from the ORM object (loaded with the user) and never serialized: `tenant_uids` is the
    # public form.
    tenant_links: list[TenantLinkOut] = Field(exclude=True)

    @computed_field  # type: ignore[prop-decorator]
    @property
    def tenant_uids(self) -> list[uuid.UUID]:
        """The tenants the user belongs to, oldest membership first."""
        links = sorted(self.tenant_links, key=lambda link: (link.created_at, link.tenant_uid))
        return [link.tenant_uid for link in links]


class UserList(BaseModel):
    items: list[UserOut]
    total: int
    limit: int
    offset: int


class InactiveUserReportItem(BaseModel):
    """One row of the inactivity report. ``inactive_since`` is the last sign-in, or the account's
    creation for a user who never signed in."""

    uid: uuid.UUID
    user_type: str
    email: str
    display_name: str
    status: str
    last_login_at: datetime | None
    created_at: datetime
    inactive_since: datetime
    days_inactive: int
    tenant_uids: list[uuid.UUID]


class InactiveUserReport(BaseModel):
    days: int
    items: list[InactiveUserReportItem]
    total: int
    limit: int
    offset: int


# The Okta lifecycle events bff-customer's event hook forwards (MPL344-D1). Lock-out and password
# expiry are not among them (Open Question Q5).
OktaLifecycleEventType = Literal[
    "user.lifecycle.activate",
    "user.lifecycle.suspend",
    "user.lifecycle.unsuspend",
    "user.lifecycle.deactivate",
    "user.lifecycle.delete.initiated",
    "user.account.update_password",
]

# The events whose outcome the event type does not tell: activate leaves the user PROVISIONED (a
# new invitation, or a reactivation that kept a passkey) or ACTIVE; a password change can be the
# step that makes a PROVISIONED user ACTIVE. For these the caller reads Okta's status and sends it.
OKTA_EVENTS_NEEDING_STATUS = frozenset({"user.lifecycle.activate", "user.account.update_password"})

# Okta's user statuses (https://developer.okta.com/docs/reference/api/users/#user-status).
OktaUserStatus = Literal[
    "STAGED",
    "PROVISIONED",
    "ACTIVE",
    "RECOVERY",
    "PASSWORD_EXPIRED",
    "LOCKED_OUT",
    "SUSPENDED",
    "DEPROVISIONED",
]


class OktaStatusEventCreate(BaseModel):
    """One Okta lifecycle event about the external user with ``okta_user_id``.

    ``okta_status`` is Okta's status read after the event: required for the events in
    ``OKTA_EVENTS_NEEDING_STATUS``, not accepted for the others (their outcome is fixed).
    """

    model_config = ConfigDict(extra="forbid")

    okta_user_id: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]
    okta_event_id: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]
    event_type: OktaLifecycleEventType
    # Okta's `published` time, with its timezone (a naive or missing time is a 422): the user
    # follows the newest event by this time, so an event without one cannot be placed.
    occurred_at: AwareDatetime
    okta_status: OktaUserStatus | None = None

    @model_validator(mode="after")
    def _status_when_needed(self) -> Self:
        needs = self.event_type in OKTA_EVENTS_NEEDING_STATUS
        if needs and self.okta_status is None:
            raise ValueError(f"okta_status is required for {self.event_type}")
        if not needs and self.okta_status is not None:
            raise ValueError(f"okta_status is not accepted for {self.event_type}")
        return self


class OktaStatusEventResult(BaseModel):
    """What the event did. ``duplicate``: Okta redelivered an event already processed (nothing was
    written; ``outcome`` is what the first delivery did)."""

    outcome: OktaStatusEventOutcome
    duplicate: bool
    status_before: UserStatus  # the user's status before the event (``user.status`` is after)
    # When this event's factor reset was done; None until bff-customer records it.
    factors_reset_at: AwareDatetime | None = None
    user: UserOut


class CustomerTenantCreate(BaseModel):
    """A customer tenant, found or made by its Salesforce Account (one tenant per customer)."""

    model_config = ConfigDict(extra="forbid")

    tenant_code: TenantCode
    name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
    salesforce_account_id: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=1, max_length=64)
    ]


class CustomerTenantOut(BaseModel):
    tenant_uid: uuid.UUID
    created: bool


class PrimaryContact(BaseModel):
    """The person who leads the customer's onboarding. `current_user_uid` is the user an earlier
    call made for this onboarding: it lets a changed email correct that user instead of adding a
    second person."""

    model_config = ConfigDict(extra="forbid")

    email: Email
    first_name: Annotated[str, StringConstraints(strip_whitespace=True, max_length=100)] | None = (
        None
    )
    last_name: Annotated[str, StringConstraints(strip_whitespace=True, max_length=100)] | None = (
        None
    )
    current_user_uid: uuid.UUID | None = None


class PrimaryContactOut(BaseModel):
    user_uid: uuid.UUID
    outcome: Literal["created", "member_added", "corrected", "unchanged"]
    is_primary: bool


class PrimaryUsersOut(BaseModel):
    user_uids: list[uuid.UUID]
    member_count: int


class StaffInTenantOut(BaseModel):
    """Whether a user is an active staff member of a tenant, and the roles they hold (the runner's
    check before a case is given to them). Ids and role names only."""

    user_uid: uuid.UUID
    tenant_uid: uuid.UUID
    active_internal: bool
    member: bool
    roles: list[str]
