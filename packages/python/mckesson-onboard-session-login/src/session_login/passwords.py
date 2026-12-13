"""Password hashing for the dev/QA-only email + password sign-in (argon2id).

Only a hash is ever stored or compared. A wrong password, a malformed stored hash and an unknown
account all cost one hash verification (`verify_dummy` stands in for the missing account), so the
time taken does not say which one it was.
"""

from __future__ import annotations

import re
import secrets
import unicodedata
from datetime import UTC, date, datetime
from functools import cache

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError

MIN_PASSWORD_LENGTH = 12
MAX_PASSWORD_LENGTH = 1024  # the same upper bound the sign-in request schemas use

# Library defaults (argon2id, the current RFC 9106 low-memory profile). Changing them later is safe:
# `verify_password` reports a stored hash that no longer matches them so it can be replaced.
_hasher = PasswordHasher()


class PasswordRefused(ValueError):
    """The password does not meet the rules for a provisioned password."""


def check_password_rules(password: str) -> None:
    """Raises `PasswordRefused`. Length only: no composition rules."""
    if len(password) < MIN_PASSWORD_LENGTH:
        raise PasswordRefused(f"the password must have at least {MIN_PASSWORD_LENGTH} characters")
    if len(password) > MAX_PASSWORD_LENGTH:
        raise PasswordRefused(f"the password must have at most {MAX_PASSWORD_LENGTH} characters")


def hash_password(password: str) -> str:
    """The argon2id hash to store. Applies `check_password_rules`."""
    check_password_rules(password)
    return _hasher.hash(password)


def verify_password(stored_hash: str, password: str) -> tuple[bool, bool]:
    """(matches, stored hash should be replaced). A hash that cannot be read never matches."""
    try:
        _hasher.verify(stored_hash, password)
    except (VerificationError, InvalidHashError):
        return False, False
    return True, _hasher.check_needs_rehash(stored_hash)


# --- first-time set-up: date of birth and security answers -------------------------------------
# Hashed exactly like a password (argon2id) after being normalised, so that "  Rex " and "rex", or
# the same date typed by a date picker, compare equal. The questions themselves are not secret.


def normalise_dob(value: str) -> str:
    """The date of birth as ``YYYY-MM-DD``. Raises ValueError for anything else (and for a date in
    the future or before 1900, which nobody can have as a birth date)."""
    try:
        parsed = date.fromisoformat(value.strip())
    except ValueError as e:
        raise ValueError("not a date") from e
    if parsed.year < 1900 or parsed > datetime.now(UTC).date():
        raise ValueError("not a plausible date of birth")
    return parsed.isoformat()


def normalise_answer(value: str) -> str:
    """Unicode-normalised, case-folded, with inner whitespace collapsed. Raises ValueError if empty
    or longer than 200 characters."""
    text = re.sub(r"\s+", " ", unicodedata.normalize("NFKC", value)).strip().casefold()
    if not text or len(text) > 200:
        raise ValueError("an answer must have 1 to 200 characters")
    return text


def hash_secret(normalised: str) -> str:
    """The argon2id hash of an already normalised date of birth or answer."""
    return _hasher.hash(normalised)


def verify_secret(stored_hash: str | None, normalised: str | None) -> bool:
    """True only if both exist and match. Costs one verification either way (a missing value is
    checked against the dummy hash), so the time taken does not say which part was wrong."""
    if stored_hash is None or normalised is None:
        verify_dummy("x")
        return False
    return verify_password(stored_hash, normalised)[0]


@cache
def _dummy_hash() -> str:
    # Made once, from a random password nobody knows, with the same parameters as real hashes.
    return _hasher.hash(secrets.token_urlsafe(32))


def verify_dummy(password: str) -> None:
    """Do the work of one verification for an account that does not exist."""
    try:
        _hasher.verify(_dummy_hash(), password)
    except (VerificationError, InvalidHashError):
        pass
