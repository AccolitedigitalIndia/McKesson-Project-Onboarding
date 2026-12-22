"""Request and response bodies for roles (auth_group), permissions (auth_permission), the
role -> permission mapping (auth_group_permission) and role assignments (user_group)."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Annotated, Self

from mckesson_db import PROVIDER_SOLUTIONS_TENANT_UID
from mckesson_db.constants import RoleType
from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

GroupName = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]
# e.g. "onboarding.review": lower-case words joined by dots or underscores.
PermissionCode = Annotated[
    str,
    StringConstraints(
        strip_whitespace=True, min_length=1, max_length=100, pattern=r"^[a-z][a-z0-9_.:]*$"
    ),
]
Description = Annotated[str, StringConstraints(strip_whitespace=True, max_length=500)]
# MPL-1184: why a permission or a role was changed. Required on every call that changes one, and
# kept in the audit record, so it is free text an administrator types: no personal data in it.
Reason = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)]


class _Audited(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    uid: uuid.UUID
    created_at: datetime
    updated_at: datetime
    created_by: uuid.UUID | None
    updated_by: uuid.UUID | None


class _Page(BaseModel):
    total: int
    limit: int
    offset: int


class ReasonBody(BaseModel):
    """The body of a call that changes something and has nothing else to send (a deactivation)."""

    model_config = ConfigDict(extra="forbid")

    reason: Reason


# --- auth_permission ---------------------------------------------------------------------------


class PermissionCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    code: PermissionCode
    description: Description | None = None
    is_active: bool = True
    reason: Reason


class PermissionUpdate(BaseModel):
    """``code`` is fixed once created: the portal checks it by name."""

    model_config = ConfigDict(extra="forbid")

    description: Description | None = None
    is_active: bool | None = None
    reason: Reason

    @model_validator(mode="after")
    def _not_empty(self) -> Self:
        if not self.model_fields_set - {"reason"}:
            raise ValueError("at least one of description, is_active is required")
        if "is_active" in self.model_fields_set and self.is_active is None:
            raise ValueError("is_active cannot be null")
        return self


class PermissionOut(_Audited):
    code: str
    description: str | None
    is_active: bool
    deactivated_at: datetime | None


class PermissionPage(_Page):
    items: list[PermissionOut]


# --- auth_group (a role) -----------------------------------------------------------------------


class GroupCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    group_name: GroupName
    role_type: RoleType
    description: Description | None = None
    is_active: bool = True
    reason: Reason


class GroupUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    group_name: GroupName | None = None
    description: Description | None = None
    is_active: bool | None = None
    reason: Reason

    @model_validator(mode="after")
    def _not_empty(self) -> Self:
        if not self.model_fields_set - {"reason"}:
            raise ValueError("at least one of group_name, description, is_active is required")
        if {"group_name", "is_active"} & self.model_fields_set and (
            ("group_name" in self.model_fields_set and self.group_name is None)
            or ("is_active" in self.model_fields_set and self.is_active is None)
        ):
            raise ValueError("group_name and is_active cannot be null")
        return self


class GroupOut(_Audited):
    group_name: str
    role_type: RoleType
    description: str | None
    is_active: bool
    deactivated_at: datetime | None


class GroupPage(_Page):
    items: list[GroupOut]


# --- auth_group_permission ---------------------------------------------------------------------


class GroupPermissionCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    permission_uid: uuid.UUID
    reason: Reason


class GroupPermissionSet(BaseModel):
    """The full list of permissions a role should carry; the role's mappings become exactly this."""

    model_config = ConfigDict(extra="forbid")

    permission_uids: list[uuid.UUID] = Field(max_length=500)
    reason: Reason


class GroupPermissionOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    uid: uuid.UUID
    group_uid: uuid.UUID
    permission_uid: uuid.UUID
    is_active: bool
    deactivated_at: datetime | None
    created_at: datetime
    created_by: uuid.UUID | None


class GroupPermissionList(BaseModel):
    items: list[GroupPermissionOut]


# --- user_group (a staff member's role in a tenant) ---------------------------------------------


class UserGroupCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    user_uid: uuid.UUID
    group_uid: uuid.UUID
    # A role is held in one tenant of the staff member. TODO: phase 1 staff sit in Provider
    # Solutions, so that is the default; make it configurable with the default tenant of new staff.
    tenant_uid: uuid.UUID = PROVIDER_SOLUTIONS_TENANT_UID


class UserGroupOut(_Audited):
    user_uid: uuid.UUID
    group_uid: uuid.UUID
    tenant_uid: uuid.UUID
    is_active: bool
    deactivated_at: datetime | None


class UserGroupPage(_Page):
    items: list[UserGroupOut]


# --- effective access --------------------------------------------------------------------------


class RoleMemberOut(BaseModel):
    """A user who holds a role: the id and the display name, never an email."""

    user_uid: uuid.UUID
    display_name: str


class RoleMemberList(BaseModel):
    role: str
    items: list[RoleMemberOut]


class StaffCheckOut(BaseModel):
    """Whether the user is active internal staff with a role and a member of the tenant."""

    user_uid: uuid.UUID
    tenant_uid: uuid.UUID
    eligible: bool


class AccessOut(BaseModel):
    """What a staff member can do: active roles and the permissions they carry, in one tenant
    (``tenant_uid`` set) or added together over every internal tenant they belong to (``None``)."""

    user_uid: uuid.UUID
    tenant_uid: uuid.UUID | None
    groups: list[str]
    permissions: list[str]
