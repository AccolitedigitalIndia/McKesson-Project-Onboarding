"""onboard.tenant"""

from __future__ import annotations

from typing import TYPE_CHECKING

from sqlalchemy import CheckConstraint, String, Text, UniqueConstraint, text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from mckesson_db.base import Base, StandardColumns, one_of, retention_days_check
from mckesson_db.constants import (
    RESERVED_INTERNAL_TENANT_UIDS,
    SCHEMA,
    TenantStatus,
    TenantType,
)

if TYPE_CHECKING:
    from mckesson_db.models.user import User
    from mckesson_db.models.user_tenant import UserTenant

_RESERVED = ", ".join(f"'{u}'" for u in RESERVED_INTERNAL_TENANT_UIDS)


class Tenant(StandardColumns, Base):
    """An organisation: an internal one (McKesson itself, or a group inside it) or one customer.

    Internal tenants are McKesson (the super tenant), Provider Solutions and SES; more can be added.
    The reserved uids in ``RESERVED_INTERNAL_TENANT_UIDS`` are always internal and always active,
    and are never deleted or renumbered (a trigger, see migrations 0003 and MTIS_0001). A member of
    the McKesson tenant sees the data of every tenant.
    """

    __tablename__ = "tenant"

    tenant_code: Mapped[str] = mapped_column(String(25))
    tenant_type: Mapped[str] = mapped_column(Text)
    name: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(Text, server_default=text("'active'"))

    user_links: Mapped[list[UserTenant]] = relationship(
        back_populates="tenant",
        lazy="raise",
        passive_deletes="all",  # the database refuses to delete a tenant that still has members
    )
    # The members, read-only: add or remove one through ``user_links``. The joins are spelled out
    # because user_tenant also points at user through created_by / updated_by.
    users: Mapped[list[User]] = relationship(
        secondary=f"{SCHEMA}.user_tenant",
        primaryjoin="Tenant.uid == UserTenant.tenant_uid",
        secondaryjoin="User.uid == UserTenant.user_uid",
        viewonly=True,
        lazy="raise",
    )

    __table_args__ = (
        UniqueConstraint("tenant_code", name="tenant_code_uk"),
        CheckConstraint("tenant_code ~ '^[A-Z][A-Z0-9_]{1,24}$'", name="code_format"),
        CheckConstraint(one_of("tenant_type", TenantType), name="type"),
        CheckConstraint(one_of("status", TenantStatus), name="status"),
        retention_days_check(),
        # The reserved uids are always internal tenants.
        CheckConstraint(
            f"uid NOT IN ({_RESERVED}) OR tenant_type = 'internal'", name="reserved_uid"
        ),
        # The reserved internal tenants can never be disabled.
        CheckConstraint(f"uid NOT IN ({_RESERVED}) OR status = 'active'", name="internal_active"),
    )
