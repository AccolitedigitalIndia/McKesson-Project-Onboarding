"""One error type for the channel, so a caller does not depend on aiokafka's."""

from __future__ import annotations


class SourceError(Exception):
    """A broker call failed (commit, dead-letter, publish). ``reason`` is the error class name,
    never a value from a message."""

    def __init__(self, operation: str, reason: str) -> None:
        super().__init__(f"{operation} failed: {reason}")
        self.operation = operation
        self.reason = reason
