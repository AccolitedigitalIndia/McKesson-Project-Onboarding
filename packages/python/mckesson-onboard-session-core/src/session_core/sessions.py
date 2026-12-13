"""Server-side sessions for users of any type.

A sign-in creates a row in ``onboard.user_session`` and returns a random secret for the cookie; only
the SHA-256 of the secret is stored. Every browser request calls
:meth:`SessionService.authenticate`, which refuses a session that is unknown, past its maximum life,
idle for too long, or whose user is no longer ``active``. Ending a session deletes its row; the
reason goes to the audit sink.

Rules the service enforces:

* A sign-in never activates an account and never changes a user's status: only ``active`` users get
  a session.
* Permissions are never written by a sign-in and never carried by the token: an **internal** user
  (staff) holds the roles an admin assigned in the portal (``user_group``), an **external** user
  their ``primary`` / ``secondary`` role, and both are read on every call, so a change applies at
  once. An external user must belong to a tenant. (``SESSION_ROLE_REFRESH_SECONDS`` and
  ``RoleRefreshRequired`` are kept for compatibility and no longer have any effect.)
* A new row and a new secret are made at every sign-in (no session fixation).
* Signing out ends **every** session of the user.
* The Okta refresh token, when kept, is stored encrypted and never in plaintext. Okta rotates it:
  store the new one with :meth:`SessionService.rotate_refresh_token` after every use.

Transactions. The service never commits. It works on whatever ``SessionStore`` it is given
(``DbSessionStore`` on one ``AsyncSession``), so the caller decides. Two things follow:

* ``login`` raising ``NoRole`` (the user's other sessions are ended) and ``refresh_roles``
  returning ``False`` (a session was deleted) have already written. **Commit before answering**,
  or a rollback undoes the write. ``refresh_roles`` returns a result instead of raising for
  exactly this reason.
* ``authenticate`` deletes an expired or idle session before raising ``SessionInvalid``. The
  rejection does not depend on that delete (the next call rejects again), so a rollback only leaves
  a row for :meth:`SessionService.purge_expired` or the next attempt to clean up.
"""

from __future__ import annotations

import hashlib
import os
import secrets
import uuid
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from typing import Any, Protocol, cast

from cryptography.fernet import Fernet, InvalidToken, MultiFernet
from mckesson_db.constants import UserStatus, UserType
from mckesson_db.models import User, UserSession
from mckesson_logging import get_logger
from sqlalchemy import delete, or_, select, update
from sqlalchemy.engine import CursorResult
from sqlalchemy.ext.asyncio import AsyncSession

from session_core.errors import (
    AuthConfigError,
    InvalidOktaToken,
    NoRole,
    NotActive,
    NoTenant,
    SessionInvalid,
)
from session_core.okta import OktaClaims
from session_core.permissions import PermissionStore, TenantDirectory
from session_core.policy import SessionPolicy
from session_core.tokens import ServiceTokenIssuer

log = get_logger(__name__)

_REFRESH_KEYS = "SESSION_REFRESH_TOKEN_KEYS"


class AuditSink(Protocol):
    """Where session events go: a sign-in, a sign-out, a session that ended and why.

    A session row is deleted when the session ends, so the table keeps no history; the event is the
    history. The default sink logs ids only; a deployment can send the same events to its audit
    store. An event never carries a token, secret, email or group. ``reason`` is a short code
    (``logout``, ``idle``, ``expired``, ``user_not_active``, ``no_role``), never free text.
    """

    def record(
        self, event: str, user_uid: uuid.UUID, session_uid: uuid.UUID | None, reason: str | None
    ) -> None: ...


class LoggingAuditSink:
    def record(
        self, event: str, user_uid: uuid.UUID, session_uid: uuid.UUID | None, reason: str | None
    ) -> None:
        log.info(
            event,
            user_id=str(user_uid),
            session_id=str(session_uid) if session_uid else None,
            reason=reason,
        )


def new_secret() -> str:
    """256 random bits, URL-safe: the value of the session cookie."""
    return secrets.token_urlsafe(32)


def hash_secret(secret: str) -> bytes:
    return hashlib.sha256(secret.encode()).digest()


class TokenVault:
    """Encrypts the Okta refresh token before it is stored.

    ``SESSION_REFRESH_TOKEN_KEYS`` holds one or more Fernet keys, comma separated. The first key
    encrypts; all of them decrypt, so a key is rotated by putting the new one first and dropping the
    old one once no session that used it can still be alive (the maximum session lifetime).
    Generate a key with ``Fernet.generate_key().decode()`` (``cryptography.fernet``).
    """

    def __init__(self, keys: Sequence[str]) -> None:
        if not keys:
            raise AuthConfigError(f"{_REFRESH_KEYS} must hold at least one key")
        try:
            self._fernet = MultiFernet([Fernet(key) for key in keys])
        except (ValueError, TypeError):
            raise AuthConfigError(f"{_REFRESH_KEYS} must hold valid Fernet keys") from None

    @classmethod
    def from_env(cls, environ: Mapping[str, str] | None = None) -> TokenVault | None:
        env = os.environ if environ is None else environ
        raw = env.get(_REFRESH_KEYS, "").strip()
        if not raw:
            return None
        return cls([key.strip() for key in raw.split(",") if key.strip()])

    def encrypt(self, plaintext: str) -> bytes:
        return self._fernet.encrypt(plaintext.encode())

    def decrypt(self, ciphertext: bytes) -> str:
        try:
            return self._fernet.decrypt(ciphertext).decode()
        except InvalidToken:
            raise AuthConfigError(
                f"a stored refresh token cannot be decrypted with {_REFRESH_KEYS}"
            ) from None


@dataclass(frozen=True)
class UserRef:
    """The user a sign-in is for. The caller finds them (matching the Okta identity is its job)."""

    uid: uuid.UUID
    user_type: str
    status: str


@dataclass(frozen=True)
class SessionView:
    uid: uuid.UUID
    user_uid: uuid.UUID
    user_type: str
    user_status: str
    idp_issuer: str
    expires_at: datetime
    last_seen_at: datetime
    role_refreshed_at: datetime


@dataclass(frozen=True)
class NewSession:
    user_uid: uuid.UUID
    token_hash: bytes
    idp_issuer: str
    idp_session_id: str | None
    expires_at: datetime
    now: datetime
    refresh_token_enc: bytes | None


@dataclass(frozen=True)
class IssuedSession:
    secret: str
    session_uid: uuid.UUID
    expires_at: datetime


def session_problem(view: SessionView, policy: SessionPolicy, now: datetime) -> str | None:
    """Why a session may not be used right now, or ``None`` if it is live.

    The one rule for "is this session live", used by the backend on every request and meant to be
    used by every service that loads a session, so the checks are written once.
    """
    if now >= view.expires_at:
        return "expired"
    if now - view.last_seen_at > policy.idle_timeout:
        return "idle"
    if view.user_status != UserStatus.ACTIVE:
        return "user_not_active"
    return None


class SessionReader(Protocol):
    """What a service needs: look a session up. It never writes."""

    async def get(self, session_uid: uuid.UUID) -> SessionView | None: ...


class SessionStore(SessionReader, Protocol):
    async def create(self, new: NewSession) -> SessionView: ...
    async def get_by_hash(self, token_hash: bytes) -> SessionView | None: ...
    async def touch(self, session_uid: uuid.UUID, now: datetime) -> None: ...
    async def mark_roles_refreshed(self, session_uid: uuid.UUID, now: datetime) -> None: ...
    async def delete(self, session_uid: uuid.UUID) -> None: ...
    async def lock_user(self, user_uid: uuid.UUID) -> None: ...
    async def delete_for_user(self, user_uid: uuid.UUID) -> int: ...
    async def delete_expired(self, now: datetime, limit: int, idle_before: datetime) -> int: ...
    async def refresh_token_enc(self, session_uid: uuid.UUID) -> bytes | None: ...
    async def set_refresh_token_enc(self, session_uid: uuid.UUID, value: bytes) -> bool: ...


class DbSessionStore:
    """``onboard.user_session`` on one ``AsyncSession``. Flushes, never commits."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    def _select(self) -> Any:
        return select(
            UserSession.uid,
            UserSession.user_uid,
            User.user_type,
            User.status,
            UserSession.idp_issuer,
            UserSession.expires_at,
            UserSession.last_seen_at,
            UserSession.role_refreshed_at,
        ).join(User, User.uid == UserSession.user_uid)

    @staticmethod
    def _view(row: Any) -> SessionView:
        return SessionView(
            uid=row.uid,
            user_uid=row.user_uid,
            user_type=row.user_type,
            user_status=row.status,
            idp_issuer=row.idp_issuer,
            expires_at=row.expires_at,
            last_seen_at=row.last_seen_at,
            role_refreshed_at=row.role_refreshed_at,
        )

    async def create(self, new: NewSession) -> SessionView:
        row = UserSession(
            user_uid=new.user_uid,
            token_hash=new.token_hash,
            idp_issuer=new.idp_issuer,
            idp_session_id=new.idp_session_id,
            expires_at=new.expires_at,
            last_seen_at=new.now,
            role_refreshed_at=new.now,
            idp_refresh_token_enc=new.refresh_token_enc,
        )
        self._session.add(row)
        await self._session.flush()
        view = await self.get(row.uid)
        if view is None:
            raise RuntimeError("inserted session row not found")
        return view

    async def get_by_hash(self, token_hash: bytes) -> SessionView | None:
        found = (
            await self._session.execute(self._select().where(UserSession.token_hash == token_hash))
        ).first()
        return self._view(found) if found else None

    async def get(self, session_uid: uuid.UUID) -> SessionView | None:
        found = (
            await self._session.execute(self._select().where(UserSession.uid == session_uid))
        ).first()
        return self._view(found) if found else None

    async def touch(self, session_uid: uuid.UUID, now: datetime) -> None:
        await self._session.execute(
            update(UserSession).where(UserSession.uid == session_uid).values(last_seen_at=now)
        )

    async def mark_roles_refreshed(self, session_uid: uuid.UUID, now: datetime) -> None:
        await self._session.execute(
            update(UserSession).where(UserSession.uid == session_uid).values(role_refreshed_at=now)
        )

    async def delete(self, session_uid: uuid.UUID) -> None:
        await self._session.execute(delete(UserSession).where(UserSession.uid == session_uid))

    async def lock_user(self, user_uid: uuid.UUID) -> None:
        """Take the user's row lock until this transaction ends, so two sign-ins of the same user
        take turns instead of both leaving a session behind."""
        await self._session.execute(select(User.uid).where(User.uid == user_uid).with_for_update())

    async def delete_for_user(self, user_uid: uuid.UUID) -> int:
        result = await self._session.execute(
            delete(UserSession).where(UserSession.user_uid == user_uid)
        )
        return int(cast("CursorResult[Any]", result).rowcount or 0)

    async def delete_expired(self, now: datetime, limit: int, idle_before: datetime) -> int:
        """Delete up to ``limit`` sessions that are dead: past their maximum life, or idle since
        ``idle_before``.

        ``SKIP LOCKED`` lets two purge runs overlap without waiting on or deadlocking each other.
        """
        doomed = (
            select(UserSession.uid)
            .where(or_(UserSession.expires_at <= now, UserSession.last_seen_at < idle_before))
            .order_by(UserSession.expires_at)
            .limit(limit)
            .with_for_update(skip_locked=True)
        )
        result = await self._session.execute(delete(UserSession).where(UserSession.uid.in_(doomed)))
        return int(cast("CursorResult[Any]", result).rowcount or 0)

    async def refresh_token_enc(self, session_uid: uuid.UUID) -> bytes | None:
        value = await self._session.scalar(
            select(UserSession.idp_refresh_token_enc).where(UserSession.uid == session_uid)
        )
        return bytes(value) if value is not None else None

    async def set_refresh_token_enc(self, session_uid: uuid.UUID, value: bytes) -> bool:
        result = await self._session.execute(
            update(UserSession)
            .where(UserSession.uid == session_uid)
            .values(idp_refresh_token_enc=value)
        )
        return bool(getattr(result, "rowcount", 0))


class SessionService:
    def __init__(
        self,
        store: SessionStore,
        permissions: PermissionStore,
        tenants: TenantDirectory,
        issuer: ServiceTokenIssuer,
        audit: AuditSink | None,
        policy: SessionPolicy,
        vault: TokenVault | None = None,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        self._store = store
        self._permissions = permissions
        self._tenants = tenants
        self._issuer = issuer
        self._audit = audit or LoggingAuditSink()
        self._policy = policy
        self._vault = vault
        self._clock = clock or (lambda: datetime.now(UTC))

    async def login(
        self, claims: OktaClaims, user: UserRef, refresh_token: str | None = None
    ) -> IssuedSession:
        if user.status != UserStatus.ACTIVE:
            self._audit.record("login_refused", user.uid, None, "not_active")
            raise NotActive()
        if not claims.has_uid:
            # No `uid` claim: the id fell back to `sub`, which may be a login name or the client id
            # of a client-credentials token. Never bind a session to that.
            self._audit.record("login_refused", user.uid, None, "no_uid")
            raise InvalidOktaToken("token has no uid claim")
        if refresh_token is not None and self._vault is None:
            # Never keep a token in plaintext: no key, no storage.
            raise AuthConfigError(f"{_REFRESH_KEYS} is required to store a refresh token")

        if user.user_type == UserType.INTERNAL:
            # Staff roles are assigned in the portal: read, never written from the sign-in.
            codes = await self._permissions.codes_for_user(user.uid, user.user_type)
            log.info("permissions_loaded", user_id=str(user.uid), permission_count=len(codes))
        else:
            if not await self._tenants.tenant_uids(user.uid):
                self._audit.record("login_refused", user.uid, None, "no_tenant")
                raise NoTenant()
            codes = await self._permissions.codes_for_user(user.uid, user.user_type)
            if not codes:
                # Probably the matrix groups `primary` / `secondary` are not seeded.
                log.warning("external_role_empty", user_id=str(user.uid))
        if not codes:
            self._audit.record("login_refused", user.uid, None, "no_role")
            await self.end_user_sessions(user.uid, "no_role")  # no permission, no session at all
            raise NoRole()

        # One session per user, decided only now that the sign-in is valid (a refused sign-in must
        # not sign anyone out). The row lock makes two simultaneous sign-ins take turns: the second
        # waits, then ends the first's new session instead of leaving two.
        await self._store.lock_user(user.uid)
        if await self._store.delete_for_user(user.uid):
            self._audit.record("sessions_ended", user.uid, None, "new_sign_in")

        now = self._clock()
        secret = new_secret()
        view = await self._store.create(
            NewSession(
                user_uid=user.uid,
                token_hash=hash_secret(secret),
                idp_issuer=claims.issuer,
                idp_session_id=claims.session_id,
                expires_at=now + self._policy.max_lifetime,
                now=now,
                refresh_token_enc=(
                    self._vault.encrypt(refresh_token)
                    if refresh_token is not None and self._vault is not None
                    else None
                ),
            )
        )
        self._audit.record("session_started", user.uid, view.uid, None)
        return IssuedSession(secret=secret, session_uid=view.uid, expires_at=view.expires_at)

    async def authenticate(self, secret: str) -> SessionView:
        """The live session for a cookie secret, or an exception.

        ``SessionInvalid``: unknown, expired, idle, or the user is not active (the session is
        deleted). Permissions are read from the database on every call (staff roles are assigned
        in the portal, not carried by the token), so nothing is ever stale and
        ``RoleRefreshRequired`` is no longer raised: it and :meth:`refresh_roles` stay for callers
        written against the earlier design.
        """
        view = await self._store.get_by_hash(hash_secret(secret))
        if view is None:
            raise SessionInvalid("unknown")
        now = self._clock()
        problem = session_problem(view, self._policy, now)
        if problem is not None:
            await self._store.delete(view.uid)
            self._audit.record("session_ended", view.user_uid, view.uid, problem)
            raise SessionInvalid(problem)
        if now - view.last_seen_at >= self._policy.touch_interval:
            await self._store.touch(view.uid, now)
            view = replace(view, last_seen_at=now)
        return view

    async def refresh_roles(
        self, session_uid: uuid.UUID, claims: OktaClaims, user_uid: uuid.UUID
    ) -> bool:
        """Re-read the user's permissions from their current Okta claims.

        ``claims`` must come from a fresh Okta token of this session's user, and ``user_uid`` is the
        user the caller resolved from those claims: they must match the session (``SessionInvalid``,
        reason ``identity_mismatch``, and nothing is written), and a session that is no longer live
        is refused, not revived.

        Returns ``True`` if the session carries on. Returns ``False`` if no permission is left: the
        session has then been deleted, and the caller must commit and answer 401. (A result, not an
        exception: the writes must survive the caller's transaction handling.)
        """
        view = await self._store.get(session_uid)
        if view is None:
            raise SessionInvalid("unknown")
        problem = session_problem(view, self._policy, self._clock())
        if problem is not None:
            await self._store.delete(view.uid)
            self._audit.record("session_ended", view.user_uid, view.uid, problem)
            raise SessionInvalid(problem)
        if view.user_uid != user_uid or view.idp_issuer != claims.issuer:
            self._audit.record("refresh_refused", view.user_uid, view.uid, "identity_mismatch")
            raise SessionInvalid("identity_mismatch")
        # Permissions are read from the portal's tables for every user type; the Okta claims only
        # prove that this is still the same person.
        codes = await self._permissions.codes_for_user(view.user_uid, view.user_type)
        if not codes:
            await self._store.delete(view.uid)
            self._audit.record("session_ended", view.user_uid, view.uid, "no_role")
            return False
        await self._store.mark_roles_refreshed(view.uid, self._clock())
        return True

    async def logout(self, secret: str) -> None:
        """Sign out: every session of the user ends, not only this one."""
        view = await self._store.get_by_hash(hash_secret(secret))
        if view is not None:
            await self.end_user_sessions(view.user_uid, "logout")

    async def end_user_sessions(self, user_uid: uuid.UUID, reason: str) -> int:
        """End all of a user's sessions. Also the entry point for an Okta event-hook handler
        (which must authenticate the hook itself: anyone who can call this can sign a user out)."""
        count = await self._store.delete_for_user(user_uid)
        self._audit.record("sessions_ended", user_uid, None, reason)
        return count

    async def purge_expired(self, limit: int = 500) -> int:
        """Delete up to ``limit`` dead sessions: past their maximum life, or idle for longer than
        the idle timeout. Run it from a scheduled job (``python -m session_core.purge``): a user who
        closes the tab never presents the cookie again, so nothing else deletes the row."""
        now = self._clock()
        count = await self._store.delete_expired(now, limit, now - self._policy.idle_timeout)
        if count:
            log.info("expired_sessions_purged", count=count)
        return count

    async def service_token(self, view: SessionView, audience: str) -> str:
        """A token for one service, listing the user's tenants as they are right now.

        An external user with no tenant (for example, their only tenant was disabled) gets no
        token: an empty list must never reach a service as if it meant something.
        """
        tenants = await self._tenants.tenant_uids(view.user_uid)
        if view.user_type != UserType.INTERNAL and not tenants:
            raise NoTenant()
        return self._issuer.mint(view.user_uid, view.uid, audience, tenants)

    async def refresh_token(self, session_uid: uuid.UUID) -> str | None:
        stored = await self._store.refresh_token_enc(session_uid)
        if stored is None or self._vault is None:
            return None
        return self._vault.decrypt(stored)

    async def rotate_refresh_token(self, session_uid: uuid.UUID, new_token: str) -> bool:
        """Store the refresh token Okta returned. Okta rotates it on every use, and replaying the
        old one can make Okta revoke the whole token family."""
        if self._vault is None:
            raise AuthConfigError(f"{_REFRESH_KEYS} is required to store a refresh token")
        stored = await self._store.set_refresh_token_enc(
            session_uid, self._vault.encrypt(new_token)
        )
        if not stored:
            log.warning("refresh_token_rotation_lost", session_id=str(session_uid))
        return stored
