"""Server-side record of one sign-in attempt (email -> password or passkey -> code).

The browser only holds an opaque, HttpOnly transaction cookie. Like the session
store, only a hash of that value is kept, and records expire after the TTL (the
store's default, or the attempt's own `ttl_seconds`).
In-memory for now (lost on restart, not shared across replicas: run ONE replica, or a request
that lands on another one loses its attempt, including a held 3.12 login); swap for a shared
store alongside the session store. A record that expires or is deleted drops any held sign-in.
"""

from __future__ import annotations

import hashlib
import secrets
import time
from dataclasses import dataclass, field
from enum import StrEnum
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from app.signin.gateway import SignedInIdentity


def now() -> float:
    return time.time()


class Step(StrEnum):
    # Sign-in
    PASSWORD = "password"  # email accepted, waiting for the password
    CODE = "code"  # first factor (password or passkey) verified, waiting for the email code
    PASSKEY = "passkey"  # email accepted, choosing password or passkey (3.3)
    # 3.12: both factors passed after a lost passkey (3.11): a new passkey or "Not now"
    REPLACE_PASSKEY = "replace_passkey"
    NOT_ACTIVATED = "not_activated"  # 3.16: can only ask for a new invitation
    OKTA_IDX = "okta_idx"  # okta_js transport: the browser is signing in with Okta directly
    # okta_js transport, invitee: opened from an email link, no address known at start
    OKTA_IDX_ACTIVATION = "okta_idx_activation"
    # okta_js transport, password recovery: the browser runs Okta's reset, the BFF holds the attempt
    OKTA_IDX_RECOVERY = "okta_idx_recovery"
    # Invitation and activation
    ACTIVATION_SIGNIN = "activation_signin"  # link checked; the Log In screen
    CREATE_PASSWORD = "create_password"  # 2.8, step 1 of 3
    CREATE_PASSKEY = "create_passkey"  # 2.7, step 2 of 3
    ENROLL_MFA = "enroll_mfa"  # 2.9, step 3 of 3: the one emailed code
    VERIFICATION_LOCKED = "verification_locked"  # 2.4: can only ask for a new invitation
    # Recovery
    RESET_SENT = "reset_sent"  # 3.7: can resend the link
    SET_NEW_PASSWORD = "set_new_password"  # 3.8


@dataclass
class SigninTransaction:
    email: str
    step: Step
    created_at: float
    # The gateway's own per-attempt data (e.g. Okta stateHandle). Never sent out.
    gateway_state: dict[str, Any] = field(default_factory=dict, repr=False)
    # True when the email matched no account but the enumeration mode is generic.
    unknown_account: bool = False
    code_attempts: int = 0
    code_sent_at: float = 0.0
    # Sign-in: the account can use a passkey. Activation: a new passkey is held.
    has_passkey: bool = False
    customer_name: str = ""
    # 2.10: a passkey could not be created here; the passkey step offers to skip it.
    passkey_failed: bool = False
    # This attempt's own lifetime; None uses the store's default (the sign-in TTL).
    ttl_seconds: int | None = None
    # Sign-in: the first factor that passed ("password" or "passkey"), for the audit trail.
    method: str = ""
    # Sign-in, 3.11: the customer can't use their passkey. After the password and the code,
    # a new passkey is offered (3.12) before the session starts.
    lost_passkey: bool = False
    # 3.12: who signed in, held until the new passkey is set up or skipped. Server-side only.
    held_identity: SignedInIdentity | None = field(default=None, repr=False)
    # Handlers of this attempt that are waiting on the provider. A duplicate of one of them (a
    # double click, a second tab) is refused meanwhile: it would reuse a state handle the first
    # already consumed. Different handlers may overlap; the step checks settle those.
    in_flight: set[str] = field(default_factory=set, repr=False)


def _hash(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def _discard(txn: SigninTransaction) -> None:
    """A record leaving the store takes the held sign-in (and its Okta tokens) with it."""
    txn.held_identity = None


class InMemoryTransactionStore:
    def __init__(self, ttl_seconds: int) -> None:
        self._ttl = ttl_seconds
        self._items: dict[str, SigninTransaction] = {}

    def _expired(self, txn: SigninTransaction) -> bool:
        ttl = txn.ttl_seconds if txn.ttl_seconds is not None else self._ttl
        return now() - txn.created_at > ttl

    def create(self, txn: SigninTransaction) -> str:
        for key in [k for k, v in self._items.items() if self._expired(v)]:
            _discard(self._items.pop(key))
        txn_id = secrets.token_urlsafe(32)
        self._items[_hash(txn_id)] = txn
        return txn_id

    def get(self, txn_id: str | None) -> SigninTransaction | None:
        if not txn_id:
            return None
        txn = self._items.get(_hash(txn_id))
        if txn is None or self._expired(txn):
            self._items.pop(_hash(txn_id), None)
            if txn is not None:
                _discard(txn)
            return None
        return txn

    def delete(self, txn_id: str | None) -> None:
        if txn_id:
            txn = self._items.pop(_hash(txn_id), None)
            if txn is not None:
                _discard(txn)
