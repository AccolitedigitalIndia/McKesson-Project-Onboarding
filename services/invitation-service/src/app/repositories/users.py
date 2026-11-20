"""All access to `onboard.user` / `onboard.user_addon_info` for invitations. Routes never build SQL.

An invited person is one external `user` row (status `invited`) plus its `user_addon_info` row,
which carries the Okta login and status. Matching is by email, case-insensitively.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime

from mckesson_db.constants import SyncState, UserStatus, UserType
from mckesson_db.models import User, UserAddonInfo
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload


class UserRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def get_external_by_email(self, email: str) -> User | None:
        user: User | None = await self._session.scalar(
            select(User)
            .options(selectinload(User.addon_info))
            .where(func.lower(User.email) == email.lower(), User.user_type == UserType.EXTERNAL)
        )
        return user

    async def mark_invited(
        self, *, email: str, display_name: str, tenant_uid: uuid.UUID, okta_status: str
    ) -> User:
        """Create the user as `invited`, or refresh an existing `invited` one (a re-send)."""
        now = datetime.now(UTC)
        user = await self.get_external_by_email(email)
        if user is None:
            user = User(
                user_type=UserType.EXTERNAL,
                tenant_uid=tenant_uid,
                email=email,
                display_name=display_name,
                status=UserStatus.INVITED,
            )
            user.addon_info = UserAddonInfo(
                okta_login=email,
                okta_status=okta_status,
                okta_created_at=now,
                last_synced_at=now,
                sync_state=SyncState.SYNCED,
            )
            self._session.add(user)
        elif user.addon_info is not None:
            user.addon_info.okta_status = okta_status
            user.addon_info.last_synced_at = now
            user.addon_info.sync_state = SyncState.SYNCED
        await self._session.commit()
        return user
