"""onboard.tenant"""

from __future__ import annotations

from typing import TYPE_CHECKING

from sqlalchemy import CheckConstraint, String, Text, UniqueConstraint, text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from mckesson_db.base import Base, StandardColumns, one_of, retention_days_check
from mckesson_db.constants import INTERNAL_TENANT_UID, TenantStatus, TenantType
from mckesson_db.models._joins import TENANT_USERS

if TYPE_CHECKING:
    from mckesson_db.models.user import User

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

    # See models/_joins.py: only the uid is the foreign key, so the ORM never rewrites user_type.
    users: Mapped[list[User]] = relationship(
        back_populates="tenant",
        lazy="raise",
        primaryjoin=TENANT_USERS,
        passive_deletes="all",  # the database refuses to delete a tenant that still has users
    )

    __table_args__ = (
        UniqueConstraint("tenant_code", name="tenant_code_uk"),
        # Target of the composite foreign key from user: it is what keeps internal users on the
        # internal tenant and external users off it.
        UniqueConstraint("uid", "tenant_type", name="tenant_uid_type_uk"),
        CheckConstraint("tenant_code ~ '^[A-Z][A-Z0-9_]{1,24}$'", name="code_format"),
        CheckConstraint(one_of("tenant_type", TenantType), name="type"),
        CheckConstraint(one_of("status", TenantStatus), name="status"),
        retention_days_check(),
        # The reserved uid is always the internal tenant, and nothing else can be internal.
        CheckConstraint(f"(uid = {_INTERNAL}) = (tenant_type = 'internal')", name="reserved_uid"),
        # The internal tenant can never be disabled.
        CheckConstraint(f"uid <> {_INTERNAL} OR status = 'active'", name="internal_active"),
    )
