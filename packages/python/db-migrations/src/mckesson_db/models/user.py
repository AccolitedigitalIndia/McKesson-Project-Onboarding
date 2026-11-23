"""onboard.user and onboard.user_addon_info"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import TYPE_CHECKING

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKeyConstraint,
    Index,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from mckesson_db.base import Base, StandardColumns, one_of, retention_days_check
from mckesson_db.constants import SCHEMA, SyncState, UserType
from mckesson_db.models._joins import TENANT_USERS, USER_ADDON_INFO, USER_PERMISSIONS

if TYPE_CHECKING:
    from mckesson_db.models.access import UserPermission
    from mckesson_db.models.tenant import Tenant


class User(StandardColumns, Base):
    """One table for staff (internal) and customers (external).

    ``(tenant_uid, user_type)`` is a composite foreign key to ``tenant(uid, tenant_type)``, so an
    internal user can only belong to the internal tenant and an external user never can. The
    identity-provider pair ``(idp_issuer, idp_user_id)`` is unique and set together or not at all;
    it is empty until the person first signs in.

    ``email`` and ``display_name`` are personal data: never log them.
    """

    __tablename__ = "user"

    user_type: Mapped[str] = mapped_column(Text)
    tenant_uid: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    idp_issuer: Mapped[str | None] = mapped_column(Text)
    idp_user_id: Mapped[str | None] = mapped_column(Text)
    email: Mapped[str] = mapped_column(Text)
    display_name: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(Text, server_default=text("'active'"))
    last_login_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    # See models/_joins.py: only the uid is the foreign key, so the ORM never rewrites user_type.
    tenant: Mapped[Tenant] = relationship(
        back_populates="users",
        lazy="raise",
        primaryjoin=TENANT_USERS,
    )
    addon_info: Mapped[UserAddonInfo | None] = relationship(
        back_populates="user",
        lazy="raise",
        uselist=False,
        cascade="all, delete-orphan",
        passive_deletes=True,  # the database cascades the delete
        primaryjoin=USER_ADDON_INFO,
    )
    permission_grants: Mapped[list[UserPermission]] = relationship(
        back_populates="user",
        lazy="raise",
        cascade="all, delete-orphan",
        passive_deletes=True,
        primaryjoin=USER_PERMISSIONS,
    )

    __table_args__ = (
        # Target of the composite foreign keys from user_addon_info and user_permission.
        UniqueConstraint("uid", "user_type", name="user_uid_type_uk"),
        UniqueConstraint("idp_issuer", "idp_user_id", name="user_idp_uk"),
        CheckConstraint(one_of("user_type", UserType), name="type"),
        # No CHECK on status (dropped in migration 0004): UserStatus lists the valid values.
        retention_days_check(),
        # The issuer and the id are set together or not at all.
        CheckConstraint("(idp_issuer IS NULL) = (idp_user_id IS NULL)", name="idp_pair"),
        ForeignKeyConstraint(
            ["tenant_uid", "user_type"],
            [f"{SCHEMA}.tenant.uid", f"{SCHEMA}.tenant.tenant_type"],
            name="user_tenant_fk",
        ),
        Index("user_tenant_idx", "tenant_uid"),
        Index("user_email_idx", text("lower(email)")),
        # One external person per email (case-insensitive): two concurrent invitations for the same
        # address cannot both create a row. Staff (internal) emails are not constrained here.
        Index(
            "user_external_email_idx",
            text("lower(email)"),
            unique=True,
            postgresql_where=text("user_type = 'external'"),
        ),
    )


class UserAddonInfo(StandardColumns, Base):
    """The Okta account details of an external user, one row per user.

    Internal users cannot have a row (the composite foreign key pins ``user_type`` to external).
    ``okta_status`` is not constrained: the Okta status values have not been checked in a test org.
    """

    __tablename__ = "user_addon_info"

    user_uid: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    user_type: Mapped[str] = mapped_column(Text, server_default=text("'external'"))
    okta_login: Mapped[str] = mapped_column(Text)
    okta_user_id: Mapped[str | None] = mapped_column(Text)  # Okta's id (00u...); set on invite
    okta_status: Mapped[str | None] = mapped_column(Text)
    okta_created_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    okta_activated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_synced_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    sync_state: Mapped[str] = mapped_column(Text, server_default=text("'pending'"))
    sync_error: Mapped[str | None] = mapped_column(Text)
    is_primary: Mapped[bool] = mapped_column(Boolean, server_default=text("false"))

    user: Mapped[User] = relationship(
        back_populates="addon_info",
        lazy="raise",
        primaryjoin=USER_ADDON_INFO,
    )

    __table_args__ = (
        UniqueConstraint("user_uid", name="user_addon_info_user_uk"),  # one row per user
        CheckConstraint("user_type = 'external'", name="type"),
        CheckConstraint(one_of("sync_state", SyncState), name="sync"),
        retention_days_check(),
        # One Okta account links to at most one portal user (migration 0005).
        Index(
            "user_addon_info_okta_user_id_idx",
            "okta_user_id",
            unique=True,
            postgresql_where=text("okta_user_id IS NOT NULL"),
        ),
        ForeignKeyConstraint(
            ["user_uid", "user_type"],
            [f"{SCHEMA}.user.uid", f"{SCHEMA}.user.user_type"],
            name="user_addon_info_user_fk",
            ondelete="CASCADE",
        ),
    )
