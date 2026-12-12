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
from mckesson_db.models._joins import USER_ADDON_INFO, USER_GROUPS

if TYPE_CHECKING:
    from mckesson_db.models.access import UserGroup
    from mckesson_db.models.tenant import Tenant
    from mckesson_db.models.user_tenant import UserTenant


class User(StandardColumns, Base):
    """One table for staff (internal) and customers (external).

    A user belongs to one or more tenants (``tenant_links``, the ``user_tenant`` table); an internal
    user can only belong to the internal tenant and an external user never can. The person's
    identity-provider account is not stored here: an external user's Okta id is
    ``user_addon_info.okta_user_id`` (migration 0007 dropped ``idp_issuer`` / ``idp_user_id``).

    ``email`` and ``display_name`` are personal data: never log them.
    """

    __tablename__ = "user"

    user_type: Mapped[str] = mapped_column(Text)
    email: Mapped[str] = mapped_column(Text)
    display_name: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(Text, server_default=text("'active'"))
    last_login_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    tenant_links: Mapped[list[UserTenant]] = relationship(
        back_populates="user",
        foreign_keys="UserTenant.user_uid",  # not created_by / updated_by
        lazy="raise",
        cascade="all, delete-orphan",
        passive_deletes=True,  # the database cascades the delete
    )
    # The tenants, read-only: add or remove one through ``tenant_links``. The joins are spelled out
    # because user_tenant also points at user through created_by / updated_by.
    tenants: Mapped[list[Tenant]] = relationship(
        secondary=f"{SCHEMA}.user_tenant",
        primaryjoin="User.uid == UserTenant.user_uid",
        secondaryjoin="Tenant.uid == UserTenant.tenant_uid",
        viewonly=True,
        lazy="raise",
    )
    # See models/_joins.py: only the uid is the foreign key, so the ORM never rewrites user_type.
    addon_info: Mapped[UserAddonInfo | None] = relationship(
        back_populates="user",
        lazy="raise",
        uselist=False,
        cascade="all, delete-orphan",
        passive_deletes=True,  # the database cascades the delete
        primaryjoin=USER_ADDON_INFO,
    )
    group_grants: Mapped[list[UserGroup]] = relationship(
        back_populates="user",
        lazy="raise",
        cascade="all, delete-orphan",
        passive_deletes=True,
        primaryjoin=USER_GROUPS,
    )

    __table_args__ = (
        # Target of the composite foreign keys from user_addon_info and user_group.
        UniqueConstraint("uid", "user_type", name="user_uid_type_uk"),
        CheckConstraint(one_of("user_type", UserType), name="type"),
        # No CHECK on status (dropped in migration 0004): UserStatus lists the valid values.
        retention_days_check(),
        Index("user_email_idx", text("lower(email)")),
        # One external person per email (case-insensitive): two concurrent invitations for the same
        # address cannot both create a row. Staff (internal) emails are not constrained here.
        # Staff are matched by email at sign-in (migration 0008), so internal emails are unique too.
        Index(
            "user_internal_email_idx",
            text("lower(email)"),
            unique=True,
            postgresql_where=text("user_type = 'internal'"),
        ),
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
    # The latest bounced invitation email Okta reported (migration 0010); null = none reported.
    invitation_bounced_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    invitation_bounce_event_id: Mapped[str | None] = mapped_column(Text)  # Okta's event uuid
    # When a new invitation email last cleared the bounce; bounces before it are ignored (0010).
    invitation_bounce_cleared_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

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
