"""onboard.auth_group, auth_permission, auth_group_permission and user_permission"""

from __future__ import annotations

import uuid
from typing import TYPE_CHECKING

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    ForeignKeyConstraint,
    Index,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from mckesson_db.base import Base, StandardColumns, retention_days_check
from mckesson_db.constants import SCHEMA
from mckesson_db.models._joins import USER_PERMISSIONS

if TYPE_CHECKING:
    from mckesson_db.models.user import User


class AuthGroup(StandardColumns, Base):
    """A group the portal knows about. ``group_name`` must match the group value in the sign-in
    token exactly (case sensitive)."""

    __tablename__ = "auth_group"

    group_name: Mapped[str] = mapped_column(Text)
    description: Mapped[str | None] = mapped_column(Text)
    is_active: Mapped[bool] = mapped_column(Boolean, server_default=text("true"))

    group_permissions: Mapped[list[AuthGroupPermission]] = relationship(
        back_populates="group",
        lazy="raise",
        cascade="all, delete-orphan",
        passive_deletes=True,  # deleting a group removes its mappings (database cascade)
    )

    __table_args__ = (
        UniqueConstraint("group_name", name="auth_group_name_uk"),
        retention_days_check(),
    )


class AuthPermission(StandardColumns, Base):
    """Something the portal checks, for example ``case.view_all``.

    Permissions are deactivated (``is_active``), not deleted: one that is mapped to a group or
    granted to a user cannot be deleted.
    """

    __tablename__ = "auth_permission"

    code: Mapped[str] = mapped_column(Text)
    description: Mapped[str | None] = mapped_column(Text)
    is_active: Mapped[bool] = mapped_column(Boolean, server_default=text("true"))

    __table_args__ = (
        UniqueConstraint("code", name="auth_permission_code_uk"),
        retention_days_check(),
    )


class AuthGroupPermission(StandardColumns, Base):
    """Which permissions a group carries (what the admin screen edits)."""

    __tablename__ = "auth_group_permission"

    group_uid: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    permission_uid: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))

    group: Mapped[AuthGroup] = relationship(back_populates="group_permissions", lazy="raise")
    permission: Mapped[AuthPermission] = relationship(lazy="raise")

    __table_args__ = (
        UniqueConstraint("group_uid", "permission_uid", name="auth_group_permission_pair_uk"),
        retention_days_check(),
        ForeignKeyConstraint(
            ["group_uid"],
            [f"{SCHEMA}.auth_group.uid"],
            name="auth_group_permission_group_fk",
            ondelete="CASCADE",
        ),
        # No cascade: a mapped permission cannot be deleted, deactivate it instead.
        ForeignKeyConstraint(
            ["permission_uid"],
            [f"{SCHEMA}.auth_permission.uid"],
            name="auth_group_permission_permission_fk",
        ),
        Index("auth_group_permission_permission_idx", "permission_uid"),
    )


class UserPermission(StandardColumns, Base):
    """A permission granted directly to one internal user, on top of those their groups give.

    Allow-only: nothing here removes a group permission. External users cannot have a row (the
    composite foreign key pins ``user_type`` to internal).
    """

    __tablename__ = "user_permission"

    user_uid: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    permission_uid: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    user_type: Mapped[str] = mapped_column(Text, server_default=text("'internal'"))

    user: Mapped[User] = relationship(
        back_populates="permission_grants",
        lazy="raise",
        primaryjoin=USER_PERMISSIONS,
    )
    permission: Mapped[AuthPermission] = relationship(lazy="raise")

    __table_args__ = (
        UniqueConstraint("user_uid", "permission_uid", name="user_permission_pair_uk"),
        CheckConstraint("user_type = 'internal'", name="type"),
        retention_days_check(),
        ForeignKeyConstraint(
            ["user_uid", "user_type"],
            [f"{SCHEMA}.user.uid", f"{SCHEMA}.user.user_type"],
            name="user_permission_user_fk",
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["permission_uid"],
            [f"{SCHEMA}.auth_permission.uid"],
            name="user_permission_permission_fk",
        ),
        Index("user_permission_permission_idx", "permission_uid"),
    )
