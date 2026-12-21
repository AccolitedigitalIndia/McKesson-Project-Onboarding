"""onboard.auth_group, auth_permission, auth_group_permission and user_group"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import TYPE_CHECKING

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    FetchedValue,
    ForeignKeyConstraint,
    Index,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from mckesson_db.base import Base, StandardColumns, one_of, retention_days_check
from mckesson_db.constants import SCHEMA, RoleType
from mckesson_db.models._joins import USER_GROUPS

if TYPE_CHECKING:
    from mckesson_db.models.user import User


class Deactivatable:
    """Rows here are never deleted: one that should no longer be used is kept and marked.

    ``is_active`` says whether the row is used; ``deactivated_at`` says since when it is not (null
    while it is). The database fills ``deactivated_at`` from ``is_active`` (trigger
    ``onboard.set_deactivated_at``), so a writer only ever sets ``is_active``; the check constraint
    ``<table>_deactivated_ck`` states the rule: ``is_active = (deactivated_at IS NULL)``.
    """

    is_active: Mapped[bool] = mapped_column(Boolean, server_default=text("true"))
    deactivated_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), server_default=FetchedValue(), server_onupdate=FetchedValue()
    )


def deactivated_check() -> CheckConstraint:
    return CheckConstraint("is_active = (deactivated_at IS NULL)", name="deactivated")


class AuthGroup(StandardColumns, Deactivatable, Base):
    """A role the portal knows about, created and changed by an admin in the portal (the sign-in
    token carries no groups). ``group_name`` is unique. ``role_type`` says whether the role is for
    staff (``internal``) or customer contacts (``external``); it is required."""

    __tablename__ = "auth_group"

    group_name: Mapped[str] = mapped_column(Text)
    description: Mapped[str | None] = mapped_column(Text)
    role_type: Mapped[str] = mapped_column(Text)

    group_permissions: Mapped[list[AuthGroupPermission]] = relationship(
        back_populates="group",
        lazy="raise",
        cascade="all, delete-orphan",
        passive_deletes=True,  # deleting a group removes its mappings (database cascade)
    )

    __table_args__ = (
        UniqueConstraint("group_name", name="auth_group_name_uk"),
        # Lets user_group point at (uid, role_type): only an internal role is given to staff.
        UniqueConstraint("uid", "role_type", name="auth_group_uid_role_type_uk"),
        CheckConstraint(one_of("role_type", RoleType), name="role_type"),
        deactivated_check(),
        retention_days_check(),
    )


class AuthPermission(StandardColumns, Deactivatable, Base):
    """Something the portal checks, for example ``case.view_all``.

    Permissions are deactivated (``is_active``), not deleted.
    """

    __tablename__ = "auth_permission"

    code: Mapped[str] = mapped_column(Text)
    description: Mapped[str | None] = mapped_column(Text)

    __table_args__ = (
        UniqueConstraint("code", name="auth_permission_code_uk"),
        deactivated_check(),
        retention_days_check(),
    )


class AuthGroupPermission(StandardColumns, Deactivatable, Base):
    """Which permissions a group carries (what the admin screen edits). A permission taken off a
    role is deactivated, not deleted: the row stays and says since when."""

    __tablename__ = "auth_group_permission"

    group_uid: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    permission_uid: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))

    group: Mapped[AuthGroup] = relationship(back_populates="group_permissions", lazy="raise")
    permission: Mapped[AuthPermission] = relationship(lazy="raise")

    __table_args__ = (
        UniqueConstraint("group_uid", "permission_uid", name="auth_group_permission_pair_uk"),
        deactivated_check(),
        retention_days_check(),
        ForeignKeyConstraint(
            ["group_uid"],
            [f"{SCHEMA}.auth_group.uid"],
            name="auth_group_permission_group_fk",
            ondelete="CASCADE",
        ),
        # No cascade: a permission is deactivated, never deleted.
        ForeignKeyConstraint(
            ["permission_uid"],
            [f"{SCHEMA}.auth_permission.uid"],
            name="auth_group_permission_permission_fk",
        ),
        Index("auth_group_permission_permission_idx", "permission_uid"),
    )


class UserGroup(StandardColumns, Deactivatable, Base):
    """A role (``auth_group``) one staff member holds in one tenant.

    The composite foreign keys pin ``user_type`` to the user's real type and ``role_type`` to the
    role's real type, and ``user_type = role_type`` says a person holds only a role of their own
    kind: staff hold internal roles, a customer contact may hold an external role (the external
    teams of workflow v2.2). A customer-contact role cannot be given to staff. The
    (user, tenant) pair must be a ``user_tenant`` membership. Roles are assigned by an admin in the
    portal; nothing here comes from the sign-in token. An assignment an admin takes away is
    deactivated, not deleted: the row stays and says since when. Only active rows count.

    ``user_type`` and ``role_type`` only exist to be the other half of those foreign keys (the
    default is ``internal``, which is what the staff assignment code relies on): an assignment of
    an external user or role must set both to ``external``.
    """

    __tablename__ = "user_group"

    user_uid: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    group_uid: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    tenant_uid: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    user_type: Mapped[str] = mapped_column(Text, server_default=text("'internal'"))
    role_type: Mapped[str] = mapped_column(Text, server_default=text("'internal'"))

    user: Mapped[User] = relationship(
        back_populates="group_grants",
        lazy="raise",
        primaryjoin=USER_GROUPS,
    )
    # Two foreign keys point at auth_group (group_fk and the typed role_fk): join on the uid alone.
    group: Mapped[AuthGroup] = relationship(
        lazy="raise",
        primaryjoin="UserGroup.group_uid == AuthGroup.uid",
        foreign_keys="[UserGroup.group_uid]",
    )

    __table_args__ = (
        UniqueConstraint("user_uid", "group_uid", "tenant_uid", name="user_group_triple_uk"),
        CheckConstraint("user_type = 'internal'", name="type"),
        CheckConstraint("role_type = 'internal'", name="role_type"),
        deactivated_check(),
        CheckConstraint("user_type = role_type", name="type_role_match"),
        retention_days_check(),
        ForeignKeyConstraint(
            ["user_uid", "user_type"],
            [f"{SCHEMA}.user.uid", f"{SCHEMA}.user.user_type"],
            name="user_group_user_fk",
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["user_uid", "tenant_uid"],
            [f"{SCHEMA}.user_tenant.user_uid", f"{SCHEMA}.user_tenant.tenant_uid"],
            name="user_group_membership_fk",
            ondelete="CASCADE",
        ),
        # No cascade: a group is deactivated, never deleted. Kept
        # next to user_group_role_fk because it is the one that reports an unknown role (the API
        # answers role_not_found); both fire, and this one is checked first.
        ForeignKeyConstraint(
            ["group_uid"], [f"{SCHEMA}.auth_group.uid"], name="user_group_group_fk"
        ),
        # The role's own type: with the check above, staff get internal roles only.
        ForeignKeyConstraint(
            ["group_uid", "role_type"],
            [f"{SCHEMA}.auth_group.uid", f"{SCHEMA}.auth_group.role_type"],
            name="user_group_role_fk",
        ),
        Index("user_group_group_idx", "group_uid"),
        Index("user_group_tenant_idx", "tenant_uid"),
    )
