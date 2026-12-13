"""In-memory stand-ins for the database, so the service rules are tested without one."""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime, timedelta

from session_core.sessions import NewSession, SessionView, UserRef


class Clock:
    def __init__(self) -> None:
        self.now = datetime(2026, 11, 23, 9, 0, tzinfo=UTC)

    def __call__(self) -> datetime:
        return self.now

    def advance(self, **kwargs: float) -> None:
        self.now += timedelta(**kwargs)


@dataclass
class Row:
    uid: uuid.UUID
    user_uid: uuid.UUID
    token_hash: bytes
    idp_issuer: str
    idp_session_id: str | None
    expires_at: datetime
    last_seen_at: datetime
    role_refreshed_at: datetime
    refresh_token_enc: bytes | None


@dataclass
class MemoryStore:
    users: dict[uuid.UUID, UserRef] = field(default_factory=dict)
    rows: dict[uuid.UUID, Row] = field(default_factory=dict)
    calls: list[str] = field(default_factory=list)  # the order of lock and delete calls

    def _view(self, row: Row) -> SessionView:
        user = self.users[row.user_uid]
        return SessionView(
            uid=row.uid,
            user_uid=row.user_uid,
            user_type=user.user_type,
            user_status=user.status,
            idp_issuer=row.idp_issuer,
            expires_at=row.expires_at,
            last_seen_at=row.last_seen_at,
            role_refreshed_at=row.role_refreshed_at,
        )

    async def create(self, new: NewSession) -> SessionView:
        row = Row(
            uid=uuid.uuid4(),
            user_uid=new.user_uid,
            token_hash=new.token_hash,
            idp_issuer=new.idp_issuer,
            idp_session_id=new.idp_session_id,
            expires_at=new.expires_at,
            last_seen_at=new.now,
            role_refreshed_at=new.now,
            refresh_token_enc=new.refresh_token_enc,
        )
        self.rows[row.uid] = row
        return self._view(row)

    async def get_by_hash(self, token_hash: bytes) -> SessionView | None:
        return next((self._view(r) for r in self.rows.values() if r.token_hash == token_hash), None)

    async def get(self, session_uid: uuid.UUID) -> SessionView | None:
        row = self.rows.get(session_uid)
        return self._view(row) if row else None

    async def touch(self, session_uid: uuid.UUID, now: datetime) -> None:
        self.rows[session_uid].last_seen_at = now

    async def mark_roles_refreshed(self, session_uid: uuid.UUID, now: datetime) -> None:
        self.rows[session_uid].role_refreshed_at = now

    async def delete(self, session_uid: uuid.UUID) -> None:
        self.rows.pop(session_uid, None)

    async def lock_user(self, user_uid: uuid.UUID) -> None:
        self.calls.append("lock_user")

    async def delete_for_user(self, user_uid: uuid.UUID) -> int:
        self.calls.append("delete_for_user")
        doomed = [uid for uid, r in self.rows.items() if r.user_uid == user_uid]
        for uid in doomed:
            del self.rows[uid]
        return len(doomed)

    async def set_refresh_token_enc(self, session_uid: uuid.UUID, value: bytes) -> bool:
        if session_uid not in self.rows:
            return False
        self.rows[session_uid].refresh_token_enc = value
        return True

    async def delete_expired(self, now: datetime, limit: int, idle_before: datetime) -> int:
        dead = [
            uid
            for uid, r in self.rows.items()
            if r.expires_at <= now or r.last_seen_at < idle_before
        ]
        doomed = dead[:limit]
        for uid in doomed:
            del self.rows[uid]
        return len(doomed)

    async def refresh_token_enc(self, session_uid: uuid.UUID) -> bytes | None:
        row = self.rows.get(session_uid)
        return row.refresh_token_enc if row else None


@dataclass
class MemoryPermissions:
    """A matrix (role name -> codes), the portal roles of staff, and the role of external users."""

    matrix: dict[str, set[str]] = field(default_factory=dict)
    # Roles an admin assigned to a staff member in the portal (user_group). A staff member with no
    # entry holds `default_staff_roles`; set an empty set to give someone no role at all.
    staff_roles: dict[uuid.UUID, set[str]] = field(default_factory=dict)
    default_staff_roles: set[str] = field(default_factory=lambda: {"Specialist"})
    roles: dict[uuid.UUID, str] = field(default_factory=dict)
    rewrites: int = 0  # calls to the deprecated replace_for_user: nothing should make them

    async def codes_for_user(self, user_uid: uuid.UUID, user_type: str) -> set[str]:
        if user_type == "internal":
            held = self.staff_roles.get(user_uid, self.default_staff_roles)
            return set().union(*(self.matrix.get(r, set()) for r in held)) if held else set()
        return set(self.matrix.get(self.roles.get(user_uid, ""), set()))

    async def replace_for_user(self, user_uid: uuid.UUID, groups: frozenset[str]) -> set[str]:
        self.rewrites += 1
        return await self.codes_for_user(user_uid, "internal")


@dataclass
class MemoryTenants:
    by_user: dict[uuid.UUID, frozenset[uuid.UUID]] = field(default_factory=dict)

    async def tenant_uids(self, user_uid: uuid.UUID) -> frozenset[uuid.UUID]:
        return self.by_user.get(user_uid, frozenset())


@dataclass
class MemoryAudit:
    events: list[tuple[str, uuid.UUID, uuid.UUID | None, str | None]] = field(default_factory=list)

    def record(
        self, event: str, user_uid: uuid.UUID, session_uid: uuid.UUID | None, reason: str | None
    ) -> None:
        self.events.append((event, user_uid, session_uid, reason))


def make_user(store: MemoryStore, user_type: str = "internal", status: str = "active") -> UserRef:
    user = UserRef(uid=uuid.uuid4(), user_type=user_type, status=status)
    store.users[user.uid] = user
    return user


def set_status(store: MemoryStore, user: UserRef, status: str) -> None:
    store.users[user.uid] = replace(user, status=status)
