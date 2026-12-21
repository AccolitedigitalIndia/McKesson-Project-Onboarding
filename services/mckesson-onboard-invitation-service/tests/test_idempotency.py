"""The memory of which keys already sent an invitation email (no HTTP)."""

from __future__ import annotations

import pytest
from app.idempotency import KeyReused, SentInvitations


class Clock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


def test_a_key_is_unknown_until_it_is_recorded() -> None:
    sent = SentInvitations()
    assert sent.was_sent("k", "a@example.com") is False
    sent.record("k", "a@example.com")
    assert sent.was_sent("k", "a@example.com") is True


def test_the_address_is_compared_without_case_or_spaces() -> None:
    sent = SentInvitations()
    sent.record("k", "Dr.Patel@Example.com")
    assert sent.was_sent("k", " dr.patel@example.com ") is True


def test_the_same_key_for_another_address_is_refused() -> None:
    sent = SentInvitations()
    sent.record("k", "a@example.com")
    with pytest.raises(KeyReused):
        sent.was_sent("k", "b@example.com")


def test_an_entry_expires() -> None:
    clock = Clock()
    sent = SentInvitations(ttl_seconds=60, clock=clock)
    sent.record("k", "a@example.com")
    clock.now += 59
    assert sent.was_sent("k", "a@example.com") is True
    clock.now += 2
    assert sent.was_sent("k", "a@example.com") is False
    assert len(sent) == 0


def test_the_store_is_bounded_and_forgets_the_oldest_first() -> None:
    sent = SentInvitations(max_entries=2)
    for key in ("one", "two", "three"):
        sent.record(key, "a@example.com")
    assert len(sent) == 2
    assert sent.was_sent("one", "a@example.com") is False
    assert sent.was_sent("three", "a@example.com") is True


def test_recording_again_refreshes_the_entry() -> None:
    clock = Clock()
    sent = SentInvitations(ttl_seconds=60, clock=clock)
    sent.record("k", "a@example.com")
    clock.now += 50
    sent.record("k", "a@example.com")
    clock.now += 50
    assert sent.was_sent("k", "a@example.com") is True


def test_the_store_keeps_no_address_in_clear() -> None:
    sent = SentInvitations()
    sent.record("k", "private.person@example.com")
    assert "private.person" not in repr(sent._sent)
