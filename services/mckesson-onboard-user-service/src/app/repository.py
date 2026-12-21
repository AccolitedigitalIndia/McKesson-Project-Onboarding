"""All database access for users. Routes never touch SQLAlchemy directly."""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from enum import StrEnum
from typing import NamedTuple, cast

from mckesson_db.constants import (
    OktaStatusEventOutcome,
    SyncState,
    TenantType,
    UserStatus,
    UserType,
)
from mckesson_db.models import Tenant, User, UserAddonInfo, UserOktaStatusEvent, UserTenant
from sqlalchemy import ColumnElement, Select, delete, func, or_, select, tuple_
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.errors import ApiError, LastTenantError
from app.schemas import UserCreate

MUTABLE_FIELDS = frozenset({"display_name", "email", "status"})
OKTA_FIELDS = frozenset({"okta_user_id", "okta_status", "okta_created_at"})


def _like(term: str) -> str:
    """A contains-pattern for ILIKE (with escape "\\"): the wildcards in the term are literal."""
    escaped = term.strip().replace("\\", "\\\\").replace("%", r"\%").replace("_", r"\_")
    return f"%{escaped}%"


class BounceOutcome(StrEnum):
    """What ``mark_invitation_bounced`` decided, so the service can log it (repositories do not)."""

    RECORDED = "recorded"
    NO_ADDON_INFO = "no_addon_info"
    OLDER_IGNORED = "older_ignored"
    BEFORE_CLEAR_IGNORED = "before_clear_ignored"
    NOT_FOUND = "not_found"


class StatusResult(NamedTuple):
    """``user`` is ``None`` for an unknown uid; ``changed`` is whether this call wrote anything."""

    user: User | None
    changed: bool


class BouncedInvitation(NamedTuple):
    user_uid: uuid.UUID
    okta_event_id: str
    bounced_at: datetime
    is_primary: bool
    tenant_uids: list[uuid.UUID]


class ContactMembership(NamedTuple):
    user_uid: uuid.UUID
    status: str
    is_primary: bool
    tenant_uids: list[uuid.UUID]


class BounceResult(NamedTuple):
    user: User | None
    outcome: BounceOutcome


@dataclass(frozen=True)
class OktaEventEffect:
    """What an Okta lifecycle event means for the OnBoard user."""

    okta_status: str | None  # Okta's status after the event
    status: UserStatus
    # A deleted Okta user: forget its id (and dates), so a new invitation creates a new one.
    forget_okta_user: bool = False
    # Clear `okta_activated_at`: the person sets their account up again (a deactivated user's
    # factors are reset), and the next activation records the new time.
    forget_activation: bool = False
    # The event does not tell the outcome: follow Okta's status read by the caller
    # (`OKTA_STATUS_TO_USER_STATUS`). `okta_status` and `status` above are then unused.
    follows_okta_status: bool = False


# Okta's user status -> the OnBoard user status. Pending user action (never finished, or
# reactivated and still to choose a password) is `invited`; RECOVERY, PASSWORD_EXPIRED and
# LOCKED_OUT are not mapped (Open Question Q5): the user keeps their status.
OKTA_STATUS_TO_USER_STATUS: dict[str, UserStatus] = {
    "STAGED": UserStatus.INVITED,
    "PROVISIONED": UserStatus.INVITED,
    "ACTIVE": UserStatus.ACTIVE,
    "SUSPENDED": UserStatus.DISABLED,
    "DEPROVISIONED": UserStatus.DISABLED,
}


# MPL344-D1. DECISION (PR 46): for an external user's status, Okta is the source of truth. An Okta
# event is applied whatever the user's status was and whoever caused it, so an unsuspend, an
# activate or a password change can bring back a user an OnBoard administrator disabled, and a
# password set during an invitation can make the invitee `active` before sign-up completes (Okta's
# real status says ACTIVE then). Recording who disabled a user, so that Okta cannot undo a staff
# decision, is a separate follow-up (it needs a new field and a rule); nothing here guards
# against it.
# An Okta delete puts the user back to `invited`, so the person can be invited again
# (the invitation-service only re-invites an `invited` user).
#
# `user.lifecycle.activate` ends in PROVISIONED (a new invitation, or a reactivation: Okta's
# deactivate removes the password but keeps the passkey and email factors) or in ACTIVE, both seen
# live on 2026-12-08. `user.account.update_password` can be the step that makes a reactivated user
# ACTIVE. For both the user follows Okta's real status. A new invitee also becomes `active` when
# their sign-up completes in bff-customer (`activate_on_signup`).
OKTA_EVENT_EFFECTS: dict[str, OktaEventEffect] = {
    "user.lifecycle.activate": OktaEventEffect(None, UserStatus.INVITED, follows_okta_status=True),
    "user.account.update_password": OktaEventEffect(
        None, UserStatus.ACTIVE, follows_okta_status=True
    ),
    "user.lifecycle.unsuspend": OktaEventEffect("ACTIVE", UserStatus.ACTIVE),
    "user.lifecycle.suspend": OktaEventEffect("SUSPENDED", UserStatus.DISABLED),
    # bff-customer also resets the person's Okta factors: a reactivation is a fresh set-up.
    "user.lifecycle.deactivate": OktaEventEffect(
        "DEPROVISIONED", UserStatus.DISABLED, forget_activation=True
    ),
    "user.lifecycle.delete.initiated": OktaEventEffect(
        None, UserStatus.INVITED, forget_okta_user=True
    ),
}


class OktaEventResult(NamedTuple):
    """``user`` is ``None`` when no external user has (or had) that Okta id.

    ``status_before`` is the user's status before this call (equal to ``user.status`` unless the
    event was applied). ``duplicate``: the event id was already processed; nothing was written.
    """

    user: User | None
    outcome: OktaStatusEventOutcome | None
    status_before: UserStatus | None
    duplicate: bool
    # When the factor reset of this event was done (None: not yet); see `mark_okta_factors_reset`.
    factors_reset_at: datetime | None = None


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
    ) -> BounceResult:
        """Record a bounced invitation email on the external user still `invited` at ``email``.

        ``user`` is ``None`` when there is no such user (an active or disabled account, a staff
        address, or an unknown one). Only the status is checked, not which kind of Okta email
        bounced. ``outcome`` says what happened, for the caller to log; with ``NO_ADDON_INFO`` the
        user was found but nothing was recorded (treat it as no pending invitation).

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
            return BounceResult(None, BounceOutcome.NOT_FOUND)
        addon = user.addon_info
        if addon is None:  # every external user gets one at create; an older row may not have it
            return BounceResult(user, BounceOutcome.NO_ADDON_INFO)
        stored = addon.invitation_bounced_at
        if stored is not None and occurred_at is not None and occurred_at < stored:
            return BounceResult(user, BounceOutcome.OLDER_IGNORED)
        cleared = addon.invitation_bounce_cleared_at
        if cleared is not None and occurred_at is not None and occurred_at < cleared:
            return BounceResult(user, BounceOutcome.BEFORE_CLEAR_IGNORED)
        addon.invitation_bounced_at = occurred_at if occurred_at is not None else func.now()
        addon.invitation_bounce_event_id = okta_event_id
        if actor is not None:
            addon.updated_by = actor
        await self._session.flush()
        return BounceResult(await self._commit_and_load(user.uid), BounceOutcome.RECORDED)

    async def bounced_invitations(
        self, limit: int, after: tuple[datetime, uuid.UUID] | None
    ) -> list[BouncedInvitation]:
        """The external users whose invitation bounce is on record and not cleared by a later send,
        oldest bounce first. ``after`` (bounced at, user) of the last one of the page before starts
        the next page past it."""
        stmt = (
            select(
                UserAddonInfo.user_uid,
                UserAddonInfo.invitation_bounce_event_id,
                UserAddonInfo.invitation_bounced_at,
                UserAddonInfo.is_primary,
            )
            .join(User, User.uid == UserAddonInfo.user_uid)
            .where(
                User.user_type == UserType.EXTERNAL,
                UserAddonInfo.invitation_bounced_at.is_not(None),
                UserAddonInfo.invitation_bounce_event_id.is_not(None),
                or_(
                    UserAddonInfo.invitation_bounce_cleared_at.is_(None),
                    UserAddonInfo.invitation_bounce_cleared_at
                    < UserAddonInfo.invitation_bounced_at,
                ),
            )
            .order_by(UserAddonInfo.invitation_bounced_at, UserAddonInfo.user_uid)
            .limit(limit)
        )
        if after is not None:
            stmt = stmt.where(
                tuple_(UserAddonInfo.invitation_bounced_at, UserAddonInfo.user_uid)
                > tuple_(after[0], after[1])
            )
        rows = (await self._session.execute(stmt)).all()
        sites = await self._tenant_uids([r[0] for r in rows])
        return [
            BouncedInvitation(
                r[0], str(r[1]), cast(datetime, r[2]), bool(r[3]), sites.get(r[0], [])
            )
            for r in rows
        ]

    async def display_names(self, uids: list[uuid.UUID]) -> list[tuple[uuid.UUID, str]]:
        """The display name of each user found (staff or customer contact); an unknown uid is left
        out. Nothing else about the person."""
        if not uids:
            return []
        rows = await self._session.execute(
            select(User.uid, User.display_name).where(User.uid.in_(uids)).order_by(User.uid)
        )
        return [(r[0], str(r[1])) for r in rows]

    async def contact_membership(self, uid: uuid.UUID) -> ContactMembership | None:
        """An external user's status, primary flag and tenants; ``None`` for an unknown uid or a
        staff member (the caller answers 404: one answer for both)."""
        row = (
            await self._session.execute(
                select(User.status, UserAddonInfo.is_primary)
                .outerjoin(UserAddonInfo, UserAddonInfo.user_uid == User.uid)
                .where(User.uid == uid, User.user_type == UserType.EXTERNAL)
            )
        ).first()
        if row is None:
            return None
        sites = await self._tenant_uids([uid])
        return ContactMembership(uid, str(row[0]), bool(row[1]), sites.get(uid, []))

    async def _tenant_uids(self, users: list[uuid.UUID]) -> dict[uuid.UUID, list[uuid.UUID]]:
        """The tenants of each user, oldest membership first."""
        if not users:
            return {}
        found: dict[uuid.UUID, list[uuid.UUID]] = {}
        rows = await self._session.execute(
            select(UserTenant.user_uid, UserTenant.tenant_uid)
            .where(UserTenant.user_uid.in_(users))
            .order_by(UserTenant.created_at, UserTenant.tenant_uid)
        )
        for user_uid, tenant_uid in rows:
            found.setdefault(user_uid, []).append(tenant_uid)
        return found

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
        return await self._commit_and_load(uid)

    async def set_status(
        self, uid: uuid.UUID, status: UserStatus, actor: uuid.UUID | None
    ) -> StatusResult:
        """Set the status; ``changed`` is False when the user already had it (nothing written).

        The row is locked first, so of two simultaneous calls the second waits, then sees the new
        status and reports ``changed=False``: a change is reported (and logged) exactly once.
        """
        user = await self._session.scalar(
            self._select().where(User.uid == uid).with_for_update(of=User)
        )
        if user is None:
            return StatusResult(None, False)
        if user.status == status:
            # Nothing to write: commit only to release the row lock, and return a fresh read.
            return StatusResult(await self._commit_and_load(uid), False)
        return StatusResult(await self._apply(user, {"status": status}, actor), True)

    async def ensure_external_tenant(
        self, tenant_code: str, name: str, actor: uuid.UUID | None
    ) -> tuple[Tenant, bool]:
        """The customer tenant with this code, and whether this call made it (committed).

        An existing external tenant is returned as it is (its name is not changed). A code that
        belongs to an internal tenant is a 409 ``tenant_code_taken``: a customer can never be put
        into an internal tenant.
        """
        find = select(Tenant).where(Tenant.tenant_code == tenant_code)
        tenant = await self._session.scalar(find)
        created = False
        if tenant is not None and tenant.tenant_type != TenantType.EXTERNAL:
            # Only an existing row can be of another type (one made here is external).
            raise ApiError(
                409, "tenant_code_taken", "This tenant code already belongs to another tenant"
            )
        if tenant is None:
            tenant = Tenant(
                tenant_code=tenant_code,
                tenant_type=TenantType.EXTERNAL,
                name=name,
                created_by=actor,
                updated_by=actor,
            )
            try:
                async with self._session.begin_nested():
                    self._session.add(tenant)
                created = True
            except IntegrityError:
                # A simultaneous request made it first: use theirs.
                tenant = await self._session.scalar(find)
                if tenant is None:
                    raise
        await self._session.commit()
        await self._session.refresh(tenant)
        return tenant, created

    async def get_tenant(self, uid: uuid.UUID) -> Tenant | None:
        return await self._session.scalar(select(Tenant).where(Tenant.uid == uid))

    async def list_tenants(self, uids: list[uuid.UUID]) -> list[Tenant]:
        """The tenants with these uids (one that does not exist is left out), by code."""
        if not uids:
            return []
        rows = await self._session.scalars(
            select(Tenant).where(Tenant.uid.in_(uids)).order_by(Tenant.tenant_code)
        )
        return list(rows)

    async def external_tenants_named(self, name: str) -> list[Tenant]:
        """The customer (external) tenants whose name equals ``name``, ignoring case and the
        spaces at both ends, by code. An internal tenant never counts."""
        wanted = name.strip().lower()
        if not wanted:
            return []
        rows = await self._session.scalars(
            select(Tenant)
            .where(
                Tenant.tenant_type == TenantType.EXTERNAL,
                func.lower(func.btrim(Tenant.name)) == wanted,
            )
            .order_by(Tenant.tenant_code)
            .limit(5)
        )
        return list(rows)

    async def mark_invited(self, uid: uuid.UUID, actor: uuid.UUID | None) -> StatusResult:
        """Move an external user from ``pending_approval`` to ``invited``.

        ``pending_approval`` is what the onboarding makes the contact: recorded, not yet invited.
        The invitation-service calls this when it sends the first invitation. ``user`` is ``None``
        for an unknown uid or an internal user. ``changed`` is False, with the user as it is, when
        the user was not pending (already ``invited``, or ``active`` / ``disabled``): the caller
        reads the status to tell them apart. The row is locked first, so two simultaneous calls
        report the change once.
        """
        user = await self._session.scalar(
            self._select()
            .where(User.uid == uid, User.user_type == UserType.EXTERNAL)
            .with_for_update(of=User)
        )
        if user is None:
            return StatusResult(None, False)
        if user.status != UserStatus.PENDING_APPROVAL:
            return StatusResult(await self._commit_and_load(uid), False)
        return StatusResult(await self._apply(user, {"status": UserStatus.INVITED}, actor), True)

    async def tenant_uid_for_code(
        self,
        tenant_code: str,
        *,
        create: bool,
        actor: uuid.UUID | None,
        name: str | None = None,
    ) -> tuple[uuid.UUID, bool]:
        """The uid of the tenant with this code, and whether this call created it.

        With `create` a missing tenant is made (an active customer tenant named after its code);
        without it a missing tenant is a 422. The row is flushed, not committed: it is committed
        with the membership that needs it, so a refused membership leaves no tenant behind.
        """
        find = select(Tenant.uid).where(Tenant.tenant_code == tenant_code)
        uid = await self._session.scalar(find)
        if uid is not None:
            return uid, False
        if not create:
            raise ApiError(422, "tenant_not_found", "No tenant has that tenant_code")
        tenant = Tenant(
            tenant_code=tenant_code,
            tenant_type=TenantType.EXTERNAL,
            name=name or tenant_code,
            created_by=actor,
            updated_by=actor,
        )
        try:
            async with self._session.begin_nested():
                self._session.add(tenant)
        except IntegrityError:
            # A simultaneous request made it first: use theirs.
            uid = await self._session.scalar(find)
            if uid is None:
                raise
            return uid, False
        return tenant.uid, True

    async def apply_okta_status_event(
        self,
        *,
        okta_user_id: str,
        okta_event_id: str,
        event_type: str,
        occurred_at: datetime,
        okta_status: str | None = None,
        actor: uuid.UUID | None,
    ) -> OktaEventResult:
        """Apply one Okta lifecycle event to the external user with that Okta id, and keep it.

        * A redelivered event (same ``okta_event_id``) writes nothing (``duplicate``).
        * The user follows the newest event by Okta's time: an event older than one already
          applied is recorded as ``superseded`` and changes nothing. So is an event about an Okta
          account the user no longer has (deleted, then possibly re-invited with a new one).
        * Otherwise the status and ``okta_status`` take the event's effect (``applied``, or
          ``unchanged`` when the user already was in that state). For an event that follows
          Okta's status (activate, password change), ``okta_status`` is the status the caller read
          and the user status is mapped from it (``OKTA_STATUS_TO_USER_STATUS``).

        The user row is locked first, so two events for one user are applied one after the other.
        ``occurred_at`` is Okta's ``published`` time and is required: an event without one would
        take the time of the call and could supersede genuinely newer events. Only an external
        user is ever matched.
        """
        effect = OKTA_EVENT_EFFECTS[event_type]  # the schema allows only these types
        seen = await self._seen_okta_event(okta_event_id)
        if seen is not None:
            return seen

        user = await self._session.scalar(
            self._select()
            .join(UserAddonInfo, UserAddonInfo.user_uid == User.uid)
            .where(
                UserAddonInfo.okta_user_id == okta_user_id,
                User.user_type == UserType.EXTERNAL,
            )
            .with_for_update(of=User)
        )
        current_account = user is not None
        if user is None:
            # An Okta id the user had before (since deleted): the event is history only.
            earlier = await self._session.scalar(
                select(UserOktaStatusEvent.user_uid)
                .where(UserOktaStatusEvent.okta_user_id == okta_user_id)
                .limit(1)
            )
            if earlier is not None:
                user = await self._session.scalar(
                    self._select()
                    .where(User.uid == earlier, User.user_type == UserType.EXTERNAL)
                    .with_for_update(of=User)
                )
        if user is None or user.addon_info is None:
            await self._session.rollback()  # nothing was written
            return OktaEventResult(None, None, None, False)

        when = occurred_at
        newest = await self._session.scalar(
            select(func.max(UserOktaStatusEvent.occurred_at)).where(
                UserOktaStatusEvent.user_uid == user.uid,
                UserOktaStatusEvent.outcome != OktaStatusEventOutcome.SUPERSEDED,
            )
        )
        before = UserStatus(user.status)
        addon = user.addon_info
        if effect.follows_okta_status:
            new_okta_status = okta_status
            status = OKTA_STATUS_TO_USER_STATUS.get(okta_status or "", before)
        else:
            new_okta_status = effect.okta_status
            status = effect.status
        if not current_account or (newest is not None and when < newest):
            outcome = OktaStatusEventOutcome.SUPERSEDED
        else:
            changed = before != status or addon.okta_status != new_okta_status
            if effect.forget_okta_user:
                changed = True  # the Okta id itself goes
                addon.okta_user_id = None
                addon.okta_created_at = None
                addon.okta_activated_at = None
            elif effect.forget_activation:
                changed = changed or addon.okta_activated_at is not None
                addon.okta_activated_at = None
            elif status is UserStatus.ACTIVE and addon.okta_activated_at is None:
                addon.okta_activated_at = when
            user.status = status
            addon.okta_status = new_okta_status
            addon.last_synced_at = func.now()
            if actor is not None:
                user.updated_by = actor
                addon.updated_by = actor
            outcome = (
                OktaStatusEventOutcome.APPLIED if changed else OktaStatusEventOutcome.UNCHANGED
            )
        self._session.add(
            UserOktaStatusEvent(
                user_uid=user.uid,
                okta_event_id=okta_event_id,
                event_type=event_type,
                okta_user_id=okta_user_id,
                occurred_at=when,
                okta_status=new_okta_status,
                status_before=before,
                status_after=UserStatus(user.status),
                outcome=outcome,
                created_by=actor,
                updated_by=actor,
            )
        )
        try:
            await self._session.flush()
        except IntegrityError:
            # The same event delivered twice at once: the other delivery wrote it first.
            await self._session.rollback()
            seen = await self._seen_okta_event(okta_event_id)
            if seen is None:
                raise
            return seen
        return OktaEventResult(await self._commit_and_load(user.uid), outcome, before, False)

    async def _seen_okta_event(self, okta_event_id: str) -> OktaEventResult | None:
        """The result of an event already processed, or ``None``."""
        row = await self._session.scalar(
            select(UserOktaStatusEvent).where(UserOktaStatusEvent.okta_event_id == okta_event_id)
        )
        if row is None:
            return None
        outcome = OktaStatusEventOutcome(row.outcome)
        before = UserStatus(row.status_before)
        await self._session.commit()  # ends the read transaction
        return OktaEventResult(
            await self.get(row.user_uid), outcome, before, True, row.factors_reset_at
        )

    async def mark_okta_factors_reset(self, okta_event_id: str) -> bool:
        """Record that the factor reset of this event was done.

        ``False`` for an unknown event, and for one that is not an applied ``activate`` (only a
        reactivation is ever reset, so the mark cannot land on any other event). Safe to repeat:
        the first time stays.
        """
        row = await self._session.scalar(
            select(UserOktaStatusEvent)
            .where(
                UserOktaStatusEvent.okta_event_id == okta_event_id,
                UserOktaStatusEvent.event_type == "user.lifecycle.activate",
                UserOktaStatusEvent.outcome == OktaStatusEventOutcome.APPLIED,
            )
            .with_for_update()
        )
        if row is None:
            await self._session.rollback()
            return False
        if row.factors_reset_at is None:
            row.factors_reset_at = datetime.now(UTC)
        await self._session.commit()
        return True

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
        q: str | None = None,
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
        if q is not None and q.strip():
            # Part of the name or of the address, any case (the staff grid's type-ahead).
            pattern = _like(q)
            conditions.append(
                or_(
                    User.email.ilike(pattern, escape="\\"),
                    User.display_name.ilike(pattern, escape="\\"),
                )
            )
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

    async def list_inactive(
        self,
        *,
        days: int,
        user_type: UserType | None,
        limit: int,
        offset: int,
        now: datetime | None = None,
    ) -> tuple[list[tuple[User, datetime]], int]:
        """Active users with no sign-in for ``days`` days, longest-inactive first.

        The reference moment is ``last_login_at``, or ``created_at`` for a user who never signed in
        (otherwise a new account would be listed on day one). Only ``active`` users are listed:
        disabled ones are already deactivated, invited ones have not started. Returns each user
        with that reference moment. ``now`` is the moment ``days`` is counted back from (default:
        the call time); pass the caller's own so it can compute ages against the same instant.
        """
        try:
            cutoff = (now or datetime.now(UTC)) - timedelta(days=days)
        except OverflowError:  # a window reaching before year 1: nobody has been inactive that long
            return [], 0
        reference = func.coalesce(User.last_login_at, User.created_at)
        conditions: list[ColumnElement[bool]] = [
            User.status == UserStatus.ACTIVE,
            reference < cutoff,
        ]
        if user_type is not None:
            conditions.append(User.user_type == user_type)
        total = await self._session.scalar(
            select(func.count()).select_from(User).where(*conditions)
        )
        rows = await self._session.execute(
            self._select()
            .add_columns(reference.label("inactive_since"))
            .where(*conditions)
            .order_by(reference, User.uid)
            .limit(limit)
            .offset(offset)
        )
        found = [(user, since) for user, since in rows.all()]
        return found, total or 0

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
