"""All database access for users. Routes never touch SQLAlchemy directly."""

from __future__ import annotations

import uuid

from mckesson_db.constants import SyncState, UserStatus, UserType
from mckesson_db.models import User, UserAddonInfo
from sqlalchemy import Select, func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.schemas import UserCreate

MUTABLE_FIELDS = frozenset({"display_name", "email", "status"})


class UserRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def create(self, data: UserCreate, actor: uuid.UUID | None) -> User:
        if data.tenant_uid is None:  # the schema fills it in
            raise ValueError("tenant_uid is required")
        user = User(
            user_type=data.user_type,
            tenant_uid=data.tenant_uid,
            email=data.email,
            display_name=data.display_name,
            **({"status": data.status} if data.status is not None else {}),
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
        return await self._commit_and_load(user.uid)

    async def get(self, uid: uuid.UUID) -> User | None:
        return await self._session.scalar(self._select().where(User.uid == uid))

    async def update(
        self, uid: uuid.UUID, changes: dict[str, object], actor: uuid.UUID | None
    ) -> User | None:
        """Apply ``changes`` to a user; ``None`` if it does not exist.

        ``updated_by`` changes only when the caller identified itself, so an anonymous edit never
        erases who made the previous one.
        """
        forbidden = sorted(set(changes) - MUTABLE_FIELDS)
        if forbidden:
            raise ValueError(f"cannot change: {', '.join(forbidden)}")
        user = await self.get(uid)
        if user is None:
            return None
        return await self._apply(user, changes, actor)

    async def set_status(
        self, uid: uuid.UUID, status: UserStatus, actor: uuid.UUID | None
    ) -> User | None:
        user = await self.get(uid)
        if user is None or user.status == status:
            return user  # already there: no write, no audit noise
        return await self._apply(user, {"status": status}, actor)

    async def _apply(self, user: User, changes: dict[str, object], actor: uuid.UUID | None) -> User:
        for field, value in changes.items():
            setattr(user, field, value)
        addon = user.addon_info
        if "email" in changes and addon is not None and addon.sync_state == SyncState.PENDING:
            # Okta has not been told about this person yet: the login follows the corrected email.
            addon.okta_login = str(changes["email"])
            if actor is not None:
                addon.updated_by = actor
        if actor is not None:
            user.updated_by = actor
        await self._session.flush()
        return await self._commit_and_load(user.uid)

    async def list_users(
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

    async def _commit_and_load(self, uid: uuid.UUID) -> User:
        """Commit now (before the response is sent), then re-read the server-set columns."""
        await self._session.commit()
        user = await self.get(uid)
        if user is None:  # cannot happen right after our own commit
            raise RuntimeError("user vanished after commit")
        return user
