"""Remember which requests already sent the invitation email, so a repeat sends nothing.

The workflow runner sends the same ``Idempotency-Key`` every time it repeats a send (its outbox
row's key), whichever call it makes: the first invitation, or a resend once the contact is
``invited``. An attempt can succeed here and still look failed to the caller (the answer is lost,
times out, or the caller fails while saving it). The caller then repeats the request, finds the
contact ``invited`` and asks for a *resend*: without this memory that is a second email to the
same person.

A key is remembered only after the email went out (Okta was asked to send it), never after a
failure, so a repeat of a failed attempt still runs. It is bound to the address it sent to: the
same key for another address is refused (``KeyReused``), because the caller must have made a
mistake. The key is the caller's opaque id; the address is kept only as a hash. Entries expire
(``TTL_SECONDS``) and the store is bounded (``MAX_ENTRIES``, oldest first).

Limit: the memory is in this process. A restart forgets it, and with several replicas a repeat
that lands on another one is not recognised (at worst a second email, as before this existed).
The runner does not depend on this memory for the case that matters most: a retry of the *first*
invitation repeats the first call (not a resend), and the service answers it from the contact's
durable state (no Okta status: deliver; an Okta status: 409 ``already_member``, "already sent").
A repeated *resend* is still protected only by this memory: move it to a store the replicas share
(the user-service's database) before running more than one replica.
"""

from __future__ import annotations

import hashlib
import time
from collections import OrderedDict
from collections.abc import Callable

TTL_SECONDS = 24 * 3600
MAX_ENTRIES = 10_000
MAX_KEY_LENGTH = 200


class KeyReused(Exception):  # noqa: N818 - a refusal, named for what the caller did
    """The key already sent an email to a different address."""


def _fingerprint(email: str) -> str:
    return hashlib.sha256(email.strip().lower().encode("utf-8")).hexdigest()


def short(key: str) -> str:
    """A short, safe form of a key for a log line."""
    return hashlib.sha256(key.encode("utf-8")).hexdigest()[:12]


class SentInvitations:
    def __init__(
        self,
        ttl_seconds: float = TTL_SECONDS,
        max_entries: int = MAX_ENTRIES,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._ttl = ttl_seconds
        self._max = max_entries
        self._clock = clock
        self._sent: OrderedDict[str, tuple[str, float]] = (
            OrderedDict()
        )  # key -> (address hash, expiry)

    def _forget_expired(self) -> None:
        now = self._clock()
        while self._sent:
            key, (_, expires) = next(iter(self._sent.items()))
            if expires > now:
                break  # entries are in the order they were made: the rest are newer
            del self._sent[key]

    def was_sent(self, key: str, email: str) -> bool:
        """True when this key already sent the email to this address. Raises ``KeyReused`` when the
        key sent one to another address."""
        self._forget_expired()
        found = self._sent.get(key)
        if found is None:
            return False
        if found[0] != _fingerprint(email):
            raise KeyReused
        return True

    def record(self, key: str, email: str) -> None:
        """The email went out for this key and address."""
        self._forget_expired()
        self._sent.pop(key, None)
        self._sent[key] = (_fingerprint(email), self._clock() + self._ttl)
        while len(self._sent) > self._max:
            self._sent.popitem(last=False)

    def __len__(self) -> int:
        return len(self._sent)
