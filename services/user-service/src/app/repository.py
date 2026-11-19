"""All database access for users. Routes never touch SQLAlchemy directly."""

from __future__ import annotations

import uuid

from mckesson_db.constants import SyncState, UserStatus, UserType
from mckesson_db.models import User, UserAddonInfo
from sqlalchemy import Select, func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.schemas import UserCreate


class UserRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def create(self, data: UserCreate, actor: uuid.UUID | None) -> User:
        assert data.tenant_uid is not None  # the schema fills it in
        user = User(
            user_type=data.user_type,
            tenant_uid=data.tenant_uid,
            email=data.email,
            display_name=data.display_name,
            created_by=actor,
            updated_by=actor,
        )
        if data.user_type is UserType.EXTERNAL:
            # The Okta account is created later by the provisioning job; this row says "not yet".
            user.addon_info = UserAddonInfo(
                okta_login=data.email,
                sync_state=SyncState.PENDING,
                created_by=actor,
                updated_by=actor,
            )
        self._session.add(user)
        await self._session.flush()
        return await self._load(user.uid)

    async def get(self, uid: uuid.UUID) -> User | None:
        return await self._session.scalar(self._select().where(User.uid == uid))

    async def list(
        self,
        *,
        tenant_uid: uuid.UUID | None,
        user_type: UserType | None,
        status: UserStatus | None,
        email: str | None,
        limit: int,
        offset: int,
    ) -> tuple[list[User], int]:
        conditions = []
        if tenant_uid is not None:
            conditions.append(User.tenant_uid == tenant_uid)
        if user_type is not None:
            conditions.append(User.user_type == user_type)
        if status is not None:
            conditions.append(User.status == status)
        if email is not None:
            conditions.append(func.lower(User.email) == email.strip().lower())  # user_email_idx
        total = await self._session.scalar(
            select(func.count()).select_from(User).where(*conditions)
        )
        rows = await self._session.scalars(
            self._select()
            .where(*conditions)
            .order_by(User.created_at, User.uid)
            .limit(limit)
            .offset(offset)
        )
        return list(rows), total or 0

    @staticmethod
    def _select() -> Select[User]:
        return (
            select(User)
            .options(selectinload(User.addon_info))
            .execution_options(populate_existing=True)
        )

    async def _load(self, uid: uuid.UUID) -> User:
        user = await self.get(uid)
        assert user is not None
        return user
