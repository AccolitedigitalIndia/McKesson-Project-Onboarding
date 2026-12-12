"""The idempotency contract of the senders (``ActionSender.send``).

A send that runs past the timeout is cancelled and retried, so a sender that calls an outside
system must pass ``ctx.item.idempotency_key`` to it. Today the invite, notice and credit senders are
mocks (they call nothing): they must say so and name the key in their docstring, as a marker for
the real version. A sender that is not a mock must use the key in its code, unless it writes only
to the executor's own transaction (the task sender): that write is rolled back with the send.
"""

from __future__ import annotations

import inspect

from app.executor.factory import default_factory

ONLY_THE_OWN_TRANSACTION = {"create_task"}


def test_every_sender_that_calls_outside_either_passes_the_key_or_is_a_marked_mock() -> None:
    factory = default_factory()
    for kind in factory.types:
        sender = factory._registry[kind]  # noqa: SLF001  (the registry is the list to check)
        module = inspect.getmodule(sender)
        assert module is not None
        source = inspect.getsource(module)
        if kind.value in ONLY_THE_OWN_TRANSACTION:
            continue
        if "mock=True" in source:
            assert "TODO(" in source and "idempotency_key" in (module.__doc__ or ""), (
                f"{sender.__name__} is a mock: its docstring must say the real sender passes "
                "the row's idempotency_key"
            )
        else:
            assert "idempotency_key" in source, (
                f"{sender.__name__} calls an outside system and never uses the idempotency key"
            )
