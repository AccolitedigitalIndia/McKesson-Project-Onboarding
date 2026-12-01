"""All database access for users. Routes never touch SQLAlchemy directly."""

from __future__ import annotations

import logging
import uuid
from datetime import datetime

from mckesson_db.constants import SyncState, UserStatus, UserType
from mckesson_db.models import Tenant, User, UserAddonInfo, UserTenant
from sqlalchemy import ColumnElement, Select, delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.errors import ApiError
from app.schemas import UserCreate

MUTABLE_FIELDS = frozenset({"display_name", "email", "status"})
OKTA_FIELDS = frozenset({"okta_user_id", "okta_status", "okta_created_at"})

log = logging.getLogger("user_service")


class LastTenantError(Exception):
    """A user must keep at least one tenant."""


class UserRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def _tenant_uid(self, data: UserCreate) -> uuid.UUID:
        """The tenant uid: as sent, or looked up from the sent tenant code."""
        if data.tenant_uid is not None:
            return data.tenant_uid
        if data.tenant_code is None:  # the schema guarantees one of the two
            raise ValueError("tenant_uid or tenant_code is required")
        uid = await self._session.scalar(
            select(Tenant.uid).where(Tenant.tenant_code == data.tenant_code)
        )
        if uid is None:
            raise ApiError(422, "tenant_not_found", "No tenant has that tenant_code")
        return uid

    async def create(self, data: UserCreate, actor: uuid.UUID | None) -> User:
        tenant_uid = await self._tenant_uid(data)
        user = User(
            user_type=data.user_type,
            email=data.email,
            display_name=data.display_name,
            **({"status": data.status} if data.status is not None else {}),
            created_by=actor,
            updated_by=actor,
        )
        # The first tenant, written in the same transaction as the user.
        user.tenant_links = [UserTenant(tenant_uid=tenant_uid, created_by=actor, updated_by=actor)]
        if data.user_type is UserType.EXTERNAL:
            # The Okta account is created later by the provisioning job; this row says "not yet".
            user.addon_info = UserAddonInfo(
                okta_login=data.email,
                is_primary=data.is_primary,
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

    async def update_okta(
        self, uid: uuid.UUID, changes: dict[str, object], actor: uuid.UUID | None
    ) -> User | None:
        """Record what Okta reported for an external user; ``None`` if there is no such account.

        ``last_synced_at`` is stamped on every call. ``sync_state`` is left alone: it turns
        ``synced`` only when the person first signs in.
        """
        forbidden = sorted(set(changes) - OKTA_FIELDS)
        if forbidden:
            raise ValueError(f"cannot change: {', '.join(forbidden)}")
        user = await self.get(uid)
        if user is None or user.addon_info is None:  # unknown, or an internal user
            return None
        addon = user.addon_info
        for field, value in changes.items():
            setattr(addon, field, value)
        addon.last_synced_at = func.now()
        if actor is not None:
            addon.updated_by = actor
        await self._session.flush()
        return await self._commit_and_load(user.uid)

    async def mark_invitation_bounced(
        self,
        email: str,
        okta_event_id: str,
        occurred_at: datetime | None,
        actor: uuid.UUID | None,
    ) -> User | None:
        """Record a bounced invitation email on the external user still `invited` at ``email``.

        ``None`` when there is no such user (an active or disabled account, a staff address, or an
        unknown one). Only the status is checked, not which kind of Okta email bounced.

        Only the latest bounce is kept, by when it happened: a bounce older than the stored one (an
        Okta retry arriving late) changes nothing, and so does a bounce from before the last clear
        (it belongs to an earlier invitation email). Without ``occurred_at`` the time of the call
        is used. A repeated delivery of the same event is written again, which changes nothing.
        """
        user = await self._session.scalar(
            self._select().where(
                User.user_type == UserType.EXTERNAL,
                User.status == UserStatus.INVITED,
                func.lower(User.email) == email.strip().lower(),  # user_external_email_idx
            )
        )
        if user is None:
            return None
        addon = user.addon_info
        if addon is None:  # every external user gets one at create; an older row may not have it
            log.warning("invitation_bounce_not_recorded user_uid=%s reason=no_addon_info", user.uid)
            return None
        stored = addon.invitation_bounced_at
        if stored is not None and occurred_at is not None and occurred_at < stored:
            log.info("invitation_bounce_older_ignored user_uid=%s", user.uid)
            return user
        cleared = addon.invitation_bounce_cleared_at
        if cleared is not None and occurred_at is not None and occurred_at < cleared:
            log.info("invitation_bounce_before_clear_ignored user_uid=%s", user.uid)
            return user
        addon.invitation_bounced_at = occurred_at if occurred_at is not None else func.now()
        addon.invitation_bounce_event_id = okta_event_id
        if actor is not None:
            addon.updated_by = actor
        await self._session.flush()
        log.info("invitation_bounce_recorded user_uid=%s", user.uid)
        return await self._commit_and_load(user.uid)

    async def clear_invitation_bounce(self, uid: uuid.UUID, actor: uuid.UUID | None) -> User | None:
        """Forget the recorded bounce: a new invitation email has gone out.

        ``None`` if there is no such external user. The time of the clear is always stored, even
        with no bounce recorded: a bounce of the earlier email can still be on its way (an Okta
        retry, or a hook delivery not processed yet), and it must not mark the new email bounced.
        """
        user = await self.get(uid)
        if user is None or user.addon_info is None:  # unknown, or an internal user
            return None
        addon = user.addon_info
        addon.invitation_bounced_at = None
        addon.invitation_bounce_event_id = None
        addon.invitation_bounce_cleared_at = func.now()
        if actor is not None:
            addon.updated_by = actor
        await self._session.flush()
        log.info("invitation_bounce_cleared user_uid=%s", uid)
        return await self._commit_and_load(uid)

    async def set_status(
        self, uid: uuid.UUID, status: UserStatus, actor: uuid.UUID | None
    ) -> User | None:
        user = await self.get(uid)
        if user is None or user.status == status:
            return user  # already there: no write, no audit noise
        return await self._apply(user, {"status": status}, actor)

    async def add_tenant(
        self, uid: uuid.UUID, tenant_uid: uuid.UUID, actor: uuid.UUID | None
    ) -> User | None:
        """Make the user a member of another tenant; `None` if the user does not exist.

        A tenant that does not exist or has the wrong type, and a membership that already exists,
        are rejected by the database (IntegrityError).
        """
        if await self.get(uid) is None:
            return None
        self._session.add(
            UserTenant(user_uid=uid, tenant_uid=tenant_uid, created_by=actor, updated_by=actor)
        )
        await self._session.flush()
        log.info("tenant_added user_uid=%s tenant_uid=%s", uid, tenant_uid)
        return await self._commit_and_load(uid)

    async def remove_tenant(self, uid: uuid.UUID, tenant_uid: uuid.UUID) -> bool:
        """Remove one membership; `False` if the user or the membership does not exist.

        Raises `LastTenantError` for the user's only tenant. The user row is locked first so two
        concurrent removals cannot both pass the count and leave the user with none.
        """
        locked = await self._session.scalar(
            select(User.uid).where(User.uid == uid).with_for_update()
        )
        if locked is None:
            return False
        tenants = list(
            await self._session.scalars(
                select(UserTenant.tenant_uid).where(UserTenant.user_uid == uid)
            )
        )
        if tenant_uid not in tenants:
            return False
        if len(tenants) == 1:
            raise LastTenantError
        await self._session.execute(
            delete(UserTenant).where(
                UserTenant.user_uid == uid, UserTenant.tenant_uid == tenant_uid
            )
        )
        await self._session.commit()
        log.info("tenant_removed user_uid=%s tenant_uid=%s", uid, tenant_uid)
        return True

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
        conditions: list[ColumnElement[bool]] = []
        if tenant_uid is not None:
            conditions.append(
                User.uid.in_(select(UserTenant.user_uid).where(UserTenant.tenant_uid == tenant_uid))
            )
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
            .options(selectinload(User.addon_info), selectinload(User.tenant_links))
            .execution_options(populate_existing=True)
        )

    async def _commit_and_load(self, uid: uuid.UUID) -> User:
        """Commit now (before the response is sent), then re-read the server-set columns."""
        await self._session.commit()
        user = await self.get(uid)
        if user is None:  # cannot happen right after our own commit
            raise RuntimeError("user vanished after commit")
        return user
