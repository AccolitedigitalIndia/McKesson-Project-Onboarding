"""The idempotency contract of the senders (``ActionSender.send``).

A send that runs past the timeout is cancelled and retried, so a sender that calls an outside
system must pass ``ctx.item.idempotency_key`` to it. Today the invite, notice and credit senders are
mocks (``is_mock``): they call nothing. A sender that is neither a mock nor limited to the
executor's own transaction (``writes_only_own_transaction``) must use the key in its code, so a real
sender cannot be registered without it.
"""

from __future__ import annotations

import inspect

from app.executor.factory import default_factory


def test_every_sender_that_calls_outside_passes_the_key_or_is_marked() -> None:
    for kind, sender in default_factory().senders.items():
        if sender.is_mock or sender.writes_only_own_transaction:
            continue
        module = inspect.getmodule(sender)
        assert module is not None
        assert "idempotency_key" in inspect.getsource(module), (
            f"{sender.__name__} ({kind.value}) is neither a mock nor limited to its own "
            "transaction, and never uses the row's idempotency_key"
        )


def test_a_mock_is_never_also_marked_as_safe() -> None:
    for sender in default_factory().senders.values():
        assert not (sender.is_mock and sender.writes_only_own_transaction), sender.__name__
