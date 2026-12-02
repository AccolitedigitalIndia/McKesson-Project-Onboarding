"""onboard.user_tenant: which tenants a user belongs to"""

from __future__ import annotations

import uuid
from typing import TYPE_CHECKING

from sqlalchemy import ForeignKeyConstraint, Index, UniqueConstraint
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from mckesson_db.base import Base, StandardColumns, retention_days_check
from mckesson_db.constants import SCHEMA

if TYPE_CHECKING:
    from mckesson_db.models.tenant import Tenant
    from mckesson_db.models.user import User


class UserTenant(StandardColumns, Base):
    """One user belongs to one tenant: a user can have many rows, a tenant can have many members.

    The user's type must equal the tenant's type (an internal user belongs only to the internal
    tenant, an external user never does). A plain foreign key cannot say that, so a trigger does
    (``user_tenant_check_type``, migration 0005); the same migration adds triggers that refuse to
    change a user's or tenant's type while links exist. Triggers are DDL and live only in the
    migration.

    Deleting a user removes their links; a tenant that still has members cannot be deleted.
    """

    __tablename__ = "user_tenant"

    user_uid: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    tenant_uid: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))

    # user_tenant points at user three times (user_uid, created_by, updated_by): name the right one.
    user: Mapped[User] = relationship(
        back_populates="tenant_links", foreign_keys=[user_uid], lazy="raise"
    )
    tenant: Mapped[Tenant] = relationship(back_populates="user_links", lazy="raise")

    __table_args__ = (
        UniqueConstraint("user_uid", "tenant_uid", name="user_tenant_pair_uk"),
        retention_days_check(),
        ForeignKeyConstraint(
            ["user_uid"], [f"{SCHEMA}.user.uid"], name="user_tenant_user_fk", ondelete="CASCADE"
        ),
        ForeignKeyConstraint(
            ["tenant_uid"], [f"{SCHEMA}.tenant.uid"], name="user_tenant_tenant_fk"
        ),
        Index("user_tenant_tenant_idx", "tenant_uid"),
    )
