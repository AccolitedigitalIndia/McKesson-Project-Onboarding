"""Email + password sign-in for the dev and QA environments only (ADR-0009).

Okta stays the identity provider everywhere. This is a second, explicit door that exists only
where `PASSWORD_LOGIN` is on **and** `ENVIRONMENT` is `dev` or `qa`; an unset `ENVIRONMENT`
counts as production, as everywhere in this repo. It never creates a user, a role or a tenant:
it only checks a password stored for a user who already exists, then hands over to the same
`SessionService.login` the Okta sign-in uses (active status, tenant, permissions, one session per
user), so authorization is untouched.

Rules this module holds to:

* **Fail closed.** The flag with a wrong environment stops the boot; a store error is a 503.
* **One answer for every refusal** the browser can see (unknown account, wrong password, wrong user
  type, locked, no credential): the reason goes to the log only, with a support reference.
* **Lockout lives in the database** (`failed_attempts`, `locked_until`): it holds across replicas.
* Logs carry ids and reason codes, never the email, the password or the hash.
"""

from __future__ import annotations

import asyncio
import os
import uuid
from collections.abc import AsyncIterator, Callable, Mapping
from contextlib import asynccontextmanager
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING, Any, cast
from weakref import WeakKeyDictionary

from mckesson_logging import get_logger
from session_core.sessions import UserRef
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from session_login.passwords import (
    check_password_rules,
    hash_password,
    normalise_answer,
    normalise_dob,
    verify_dummy,
    verify_password,
    verify_secret,
)

if TYPE_CHECKING:
    from sqlalchemy.engine import CursorResult

log = get_logger(__name__)

FLAG_ENV = "PASSWORD_LOGIN"
ALLOWED_ENVIRONMENTS = ("dev", "qa")
# The `idp_issuer` stored on a session started this way (the column is not null).
ISSUER = "password-login"
LOGIN_PATH = "/auth/password/login"
STATUS_PATH = "/auth/password/status"
SET_PASSWORD_PATH = "/auth/password/set-password"
PASSWORD_LOGIN_PATHS = (LOGIN_PATH, STATUS_PATH, SET_PASSWORD_PATH)

MAX_FAILED_ATTEMPTS = 5
# At most this many credential checks run at once in one process. Each one holds a database
# connection and a 64 MiB argon2 verification, and the route is open to anyone who can reach it:
# without a bound, a burst of attempts would use up the connection pool the other routes share.
MAX_CONCURRENT_CHECKS = 4
# How long a request waits for a free slot before it is turned away (503) rather than queued on.
SLOT_WAIT_SECONDS = 5.0
LOCK_DURATION = timedelta(minutes=15)

_TRUE = ("1", "true", "yes", "on")

# One semaphore per event loop: a semaphore made on one loop must not be awaited on another (tests
# start a new loop each), and nothing outlives its loop.
_slots: WeakKeyDictionary[asyncio.AbstractEventLoop, asyncio.Semaphore] = WeakKeyDictionary()


def check_slots() -> asyncio.Semaphore:
    """The bound on concurrent credential checks. Take it BEFORE opening the transaction, so a
    request that waits for its turn holds no database connection (use `check_slot()`)."""
    loop = asyncio.get_running_loop()
    slots = _slots.get(loop)
    if slots is None:
        slots = _slots[loop] = asyncio.Semaphore(MAX_CONCURRENT_CHECKS)
    return slots


class CheckBusy(RuntimeError):
    """No credential-check slot became free within `SLOT_WAIT_SECONDS`."""


@asynccontextmanager
async def check_slot() -> AsyncIterator[None]:
    """Take a check slot, waiting at most `SLOT_WAIT_SECONDS`: the queue is bounded by time instead
    of growing while checks are slow. Raises `CheckBusy` when none is free."""
    slots = check_slots()
    try:
        await asyncio.wait_for(slots.acquire(), SLOT_WAIT_SECONDS)
    except TimeoutError as e:
        raise CheckBusy("no free credential-check slot") from e
    try:
        yield
    finally:
        slots.release()


class PasswordLoginNotAllowed(RuntimeError):
    """`PASSWORD_LOGIN` is on in an environment that may not have it."""


def flag_on(environ: Mapping[str, str] | None = None) -> bool:
    env = os.environ if environ is None else environ
    return (env.get(FLAG_ENV) or "").strip().lower() in _TRUE


def environment_allowed(environ: Mapping[str, str] | None = None) -> bool:
    """True only for `ENVIRONMENT` = `dev` or `qa`. Unset or anything else: False."""
    env = os.environ if environ is None else environ
    return (env.get("ENVIRONMENT") or "").strip().lower() in ALLOWED_ENVIRONMENTS


def enabled(environ: Mapping[str, str] | None = None) -> bool:
    """Whether the password sign-in is on here. Raises `PasswordLoginNotAllowed` when the flag is
    set in an environment that is not dev or qa: the app must not start in that state."""
    env = os.environ if environ is None else environ
    if not flag_on(env):
        return False
    if not environment_allowed(env):
        raise PasswordLoginNotAllowed(
            f"{FLAG_ENV} is only allowed with ENVIRONMENT="
            f"{'|'.join(ALLOWED_ENVIRONMENTS)}: unset it (unset ENVIRONMENT counts as production)"
        )
    return True


@dataclass(frozen=True)
class CredentialCheck:
    """The result of checking an email and password. `user` is set only for a valid password."""

    user: UserRef | None
    refusal: str | None = None


_FIND = text(
    """
    SELECT u.uid, u.user_type, u.status,
           c.password_hash, c.failed_attempts, c.locked_until, c.last_failed_at
      FROM onboard."user" u
      JOIN onboard.user_credential c ON c.user_uid = u.uid
     WHERE lower(u.email) = lower(:email)
       AND u.user_type = :user_type
       AND c.password_hash IS NOT NULL
       FOR UPDATE OF c SKIP LOCKED
    """
)
_FAILED = text(
    """
    UPDATE onboard.user_credential
       SET failed_attempts = :failed, locked_until = :locked_until, last_failed_at = :moment
     WHERE user_uid = :uid
    """
)
_SUCCEEDED = text(
    """
    UPDATE onboard.user_credential
       SET failed_attempts = 0, locked_until = NULL, last_failed_at = NULL,
           password_hash = COALESCE(:new_hash, password_hash)
     WHERE user_uid = :uid
    """
)


async def check_credentials(
    db: AsyncSession,
    *,
    email: str,
    password: str,
    only_user_type: str,
    now: datetime | None = None,
) -> CredentialCheck:
    """Check an email and password for a user of `only_user_type`. Writes the attempt counters:
    the caller commits the transaction before it acts on a refusal.

    Exactly one matching credential row is a candidate. None, or several people sharing the
    address, is refused without guessing. The password hash is checked off the event loop.

    The row is locked with SKIP LOCKED: an attempt that finds the account's row already being
    checked by another attempt is refused at once (as `no_credential`) instead of queueing behind
    it, so a burst of attempts on one address cannot pile up on a lock."""
    moment = now or datetime.now(UTC)
    rows = (await db.execute(_FIND, {"email": email.strip(), "user_type": only_user_type})).all()
    if len(rows) != 1:
        await asyncio.to_thread(verify_dummy, password)
        return CredentialCheck(None, "no_credential" if not rows else "ambiguous")

    row = rows[0]
    if row.locked_until is not None and row.locked_until > moment:
        await asyncio.to_thread(verify_dummy, password)
        return CredentialCheck(None, "locked")

    matches, rehash = await asyncio.to_thread(verify_password, row.password_hash, password)
    if not matches:
        failed = _recent(row.failed_attempts, row.last_failed_at, moment) + 1
        lock = failed >= MAX_FAILED_ATTEMPTS
        await db.execute(
            _FAILED,
            {
                "uid": row.uid,
                "failed": 0 if lock else failed,
                "locked_until": moment + LOCK_DURATION if lock else None,
                "moment": moment,
            },
        )
        if lock:
            log.warning("password_login_locked", user_id=str(row.uid), minutes=15)
        return CredentialCheck(None, "bad_password")

    new_hash: str | None = None
    if rehash:
        new_hash = await asyncio.to_thread(hash_password, password)
    await db.execute(_SUCCEEDED, {"uid": row.uid, "new_hash": new_hash})
    return CredentialCheck(UserRef(uid=_uuid(row.uid), user_type=row.user_type, status=row.status))


def _recent(count: int, last_failed_at: datetime | None, moment: datetime) -> int:
    """The failures that still count: those since the last one is less than `LOCK_DURATION` old.
    Older ones lapse, so four wrong tries a month ago do not make the next one lock the account."""
    if last_failed_at is None or moment - last_failed_at >= LOCK_DURATION:
        return 0
    return int(count)


def _uuid(value: object) -> uuid.UUID:
    return value if isinstance(value, uuid.UUID) else uuid.UUID(str(value))


# --- first-time password set-up (date of birth + two security answers) -------------------------


@dataclass(frozen=True)
class CredentialStatus:
    """Whether the address is a user of this app at all, whether it has chosen a password and, if
    not, the two questions to ask. `exists` is False for an unknown (or ambiguous) address."""

    exists: bool
    password_set: bool
    questions: tuple[str, str] | None


_STATUS = text(
    """
    SELECT c.password_hash IS NOT NULL AS has_password, c.question_1, c.question_2
      FROM onboard."user" u
      JOIN onboard.user_credential c ON c.user_uid = u.uid
     WHERE lower(u.email) = lower(:email) AND u.user_type = :user_type
    """
)


async def credential_status(
    db: AsyncSession, *, email: str, only_user_type: str
) -> CredentialStatus:
    """Is this address a user here, and has it a password? One cheap read, no hashing, no counters.

    The answer deliberately says whether the account exists: the page hides its button for an
    unknown address (dev and QA only, ADR-0009). An ambiguous address counts as unknown."""
    rows = (await db.execute(_STATUS, {"email": email.strip(), "user_type": only_user_type})).all()
    if len(rows) != 1:
        return CredentialStatus(False, False, None)
    row = rows[0]
    if row.has_password:
        return CredentialStatus(True, True, None)
    return CredentialStatus(True, False, (row.question_1, row.question_2))


@dataclass(frozen=True)
class SetupResult:
    """`user` is set only when the password was set; else `refusal` is the reason (log only)."""

    user: UserRef | None
    refusal: str | None = None


_FIND_SETUP = text(
    """
    SELECT u.uid, u.user_type, u.status,
           c.password_hash, c.dob_hash, c.answer_1_hash, c.answer_2_hash,
           c.setup_failed_attempts, c.setup_locked_until, c.setup_last_failed_at
      FROM onboard."user" u
      JOIN onboard.user_credential c ON c.user_uid = u.uid
     WHERE lower(u.email) = lower(:email)
       AND u.user_type = :user_type
       FOR UPDATE OF c SKIP LOCKED
    """
)
_SETUP_FAILED = text(
    """
    UPDATE onboard.user_credential
       SET setup_failed_attempts = :failed, setup_locked_until = :locked_until,
           setup_last_failed_at = :moment
     WHERE user_uid = :uid
    """
)
_SETUP_DONE = text(
    """
    UPDATE onboard.user_credential
       SET password_hash = :hash, password_changed_at = now(),
           setup_failed_attempts = 0, setup_locked_until = NULL, setup_last_failed_at = NULL,
           failed_attempts = 0, locked_until = NULL, last_failed_at = NULL
     WHERE user_uid = :uid AND password_hash IS NULL
    """
)


async def setup_password(
    db: AsyncSession,
    *,
    email: str,
    only_user_type: str,
    dob: str,
    answer_1: str,
    answer_2: str,
    password: str,
    now: datetime | None = None,
) -> SetupResult:
    """Let a user who has no password yet choose one, if they know the date of birth and both
    answers recorded for them. Raises `PasswordRefused` (rules only, before anything is looked up).

    Works once: a row that already has a password is refused, and the update itself is guarded by
    ``password_hash IS NULL``. Wrong details count against their own lockout (5 → 15 minutes) that
    is separate from the sign-in lockout. All three secrets are always verified (no early exit) and
    every refusal costs the same, so neither the time nor the answer says which one was wrong."""
    check_password_rules(password)
    moment = now or datetime.now(UTC)
    rows = (
        await db.execute(_FIND_SETUP, {"email": email.strip(), "user_type": only_user_type})
    ).all()
    if len(rows) != 1:
        await asyncio.to_thread(_verify_all, None, None, None, None)
        return SetupResult(None, "no_credential" if not rows else "ambiguous")
    row = rows[0]
    if row.password_hash is not None:
        await asyncio.to_thread(_verify_all, None, None, None, None)
        return SetupResult(None, "already_set")
    if row.setup_locked_until is not None and row.setup_locked_until > moment:
        await asyncio.to_thread(_verify_all, None, None, None, None)
        return SetupResult(None, "locked")

    given = _normalise_setup_input(dob, answer_1, answer_2)
    ok = await asyncio.to_thread(
        _verify_all, row.dob_hash, row.answer_1_hash, row.answer_2_hash, given
    )
    if not ok:
        failed = _recent(row.setup_failed_attempts, row.setup_last_failed_at, moment) + 1
        lock = failed >= MAX_FAILED_ATTEMPTS
        await db.execute(
            _SETUP_FAILED,
            {
                "uid": row.uid,
                "failed": 0 if lock else failed,
                "locked_until": moment + LOCK_DURATION if lock else None,
                "moment": moment,
            },
        )
        if lock:
            log.warning("password_setup_locked", user_id=str(row.uid), minutes=15)
        return SetupResult(None, "bad_details")

    hashed = await asyncio.to_thread(hash_password, password)
    done = await db.execute(_SETUP_DONE, {"uid": row.uid, "hash": hashed})
    if cast("CursorResult[Any]", done).rowcount != 1:
        return SetupResult(None, "already_set")
    return SetupResult(UserRef(uid=_uuid(row.uid), user_type=row.user_type, status=row.status))


def _normalise_setup_input(dob: str, a1: str, a2: str) -> tuple[str | None, str | None, str | None]:
    """The three values normalised; one that cannot be normalised becomes None (never matches)."""

    def one(fn: Callable[[str], str], value: str) -> str | None:
        try:
            return fn(value)
        except ValueError:
            return None

    return one(normalise_dob, dob), one(normalise_answer, a1), one(normalise_answer, a2)


def _verify_all(
    dob_hash: str | None,
    a1_hash: str | None,
    a2_hash: str | None,
    given: tuple[str | None, str | None, str | None] | None,
) -> bool:
    """Verify all three (never stopping at the first miss). With no stored hashes: three dummy
    verifications, so a refused set-up takes as long as a real one."""
    d, a, b = given if given is not None else (None, None, None)
    results = (
        verify_secret(dob_hash, d),
        verify_secret(a1_hash, a),
        verify_secret(a2_hash, b),
    )
    return all(results) and dob_hash is not None
