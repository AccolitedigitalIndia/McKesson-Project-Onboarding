"""Server-side sessions and pre-login records.

In-memory for now (state is lost on restart and not shared across replicas,
like the onboarding lane in bff-customer). `SessionStore` is the seam where a
Postgres or Redis store replaces it later. Only a hash of the session id is
stored, so a memory dump or log does not leak a usable cookie value.
"""

from __future__ import annotations

import hashlib
import secrets
import time
from dataclasses import dataclass, field
from typing import Protocol


def now() -> float:
    return time.time()


def _hash(session_id: str) -> str:
    return hashlib.sha256(session_id.encode("utf-8")).hexdigest()


@dataclass
class Session:
    sub: str
    email: str
    groups: list[str]
    access_token: str = field(repr=False)
    refresh_token: str | None = field(repr=False)
    access_expires_at: float
    created_at: float
    last_seen_at: float
    # Per-session DPoP proof key (private JWK); None when DPoP is off.
    dpop_key: dict[str, object] | None = field(default=None, repr=False)
    org_id: str = ""
    # Okta's permanent user id (`uid`), when the ID token carries it.
    idp_user_id: str = ""
    name: str = ""


@dataclass
class PendingLogin:
    nonce: str
    verifier: str = field(repr=False)
    created_at: float


class SessionStore(Protocol):
    def create(self, session: Session) -> str: ...
    def get(self, session_id: str) -> Session | None: ...
    def delete(self, session_id: str) -> None: ...
    def delete_for_sub(self, sub: str) -> int: ...
    def delete_for_idp_user_id(self, idp_user_id: str) -> int: ...
    def put_pending(self, state: str, pending: PendingLogin) -> None: ...
    def pop_pending(self, state: str) -> PendingLogin | None: ...


class InMemorySessionStore:
    def __init__(self) -> None:
        self._sessions: dict[str, Session] = {}
        self._pending: dict[str, PendingLogin] = {}

    def create(self, session: Session) -> str:
        session_id = secrets.token_urlsafe(32)
        self._sessions[_hash(session_id)] = session
        return session_id

    def get(self, session_id: str) -> Session | None:
        return self._sessions.get(_hash(session_id))

    def delete(self, session_id: str) -> None:
        self._sessions.pop(_hash(session_id), None)

    def delete_for_sub(self, sub: str) -> int:
        """End every session of one user (e.g. after a password reset)."""
        keys = [k for k, s in self._sessions.items() if s.sub == sub]
        for key in keys:
            del self._sessions[key]
        return len(keys)

    def delete_for_idp_user_id(self, idp_user_id: str) -> int:
        """End every session of one Okta user, matched on Okta's permanent user id.

        `sub` is whatever the token carries (it can be the login name), so after a password reset
        the user is found by `idp_user_id`, which is always Okta's id.
        """
        if not idp_user_id:
            return 0
        keys = [k for k, s in self._sessions.items() if s.idp_user_id == idp_user_id]
        for key in keys:
            del self._sessions[key]
        return len(keys)

    def put_pending(self, state: str, pending: PendingLogin) -> None:
        cutoff = now() - 600
        for key in [k for k, v in self._pending.items() if v.created_at < cutoff]:
            del self._pending[key]
        self._pending[state] = pending

    def pop_pending(self, state: str) -> PendingLogin | None:
        # Single use: a replayed callback finds nothing.
        pending = self._pending.pop(state, None)
        if pending is None or now() - pending.created_at > 600:
            return None
        return pending
