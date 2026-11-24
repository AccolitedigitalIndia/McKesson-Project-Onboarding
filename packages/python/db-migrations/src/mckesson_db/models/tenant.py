"""onboard.tenant"""

from __future__ import annotations

from typing import TYPE_CHECKING

from sqlalchemy import CheckConstraint, String, Text, UniqueConstraint, text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from mckesson_db.base import Base, StandardColumns, one_of, retention_days_check
from mckesson_db.constants import INTERNAL_TENANT_UID, SCHEMA, TenantStatus, TenantType

if TYPE_CHECKING:
    from mckesson_db.models.user import User
    from mckesson_db.models.user_tenant import UserTenant

_INTERNAL = f"'{INTERNAL_TENANT_UID}'"


class Tenant(StandardColumns, Base):
    """An organisation: McKesson itself (the one internal tenant) or one customer (external).

    The uid ``INTERNAL_TENANT_UID`` is reserved for McKesson. The database enforces that it is the
    only internal tenant, that it is never disabled, and that it is never deleted or renumbered
    (a trigger, see migration 0003).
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
        # The reserved uid is always the internal tenant, and nothing else can be internal.
        CheckConstraint(f"(uid = {_INTERNAL}) = (tenant_type = 'internal')", name="reserved_uid"),
        # The internal tenant can never be disabled.
        CheckConstraint(f"uid <> {_INTERNAL} OR status = 'active'", name="internal_active"),
    )
