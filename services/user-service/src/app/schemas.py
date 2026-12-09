"""Request and response bodies. Rules that the database enforces are not repeated here."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Annotated, Self

from mckesson_db import PROVIDER_SOLUTIONS_TENANT_UID
from mckesson_db.constants import UserStatus, UserType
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
    # Optional starting status: `invited` (an external user whose invitation was just sent) or
    # `active` (the default). `disabled` is not a starting state.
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
