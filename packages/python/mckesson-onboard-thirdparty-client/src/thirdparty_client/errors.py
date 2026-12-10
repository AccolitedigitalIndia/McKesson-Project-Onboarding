"""What the executor raises. An HTTP error status is never one of these: it is returned."""

from __future__ import annotations


class ThirdPartyError(Exception):
    """Base class: catch this to handle every failure of the framework."""


class ThirdPartyConfigError(ThirdPartyError):
    """The service is unknown or its settings (credentials, auth) are unusable. Nothing was sent."""


class ContextError(ThirdPartyError):
    """The caller's context does not fit the service's contract. Nothing was sent.

    `errors` holds the field and a message for each problem and never the value that was given
    (it may be a patient-adjacent identifier), so this is safe to log and to show.
    """

    def __init__(self, errors: list[dict[str, str]]) -> None:
        self.errors = errors
        fields = ", ".join(error["field"] for error in errors) or "(none)"
        super().__init__(f"invalid context: {fields}")


class ThirdPartyUnavailable(ThirdPartyError):
    """No response at all after every attempt (connection refused, timeout, DNS, TLS)."""

    def __init__(self, error: str, attempts: int, response_id: str) -> None:
        self.error = error  # the exception class name, never its message
        self.attempts = attempts
        self.response_id = response_id  # the archive record of the failure
        super().__init__(f"third-party service unavailable after {attempts} attempt(s): {error}")


class ThirdPartyResponseTooLarge(ThirdPartyError):
    """The body went over the service's size cap and was abandoned."""

    def __init__(self, limit: int, response_id: str) -> None:
        self.limit = limit
        self.response_id = response_id
        super().__init__(f"third-party response is over {limit} bytes")


class ArchiveConfigError(ThirdPartyError, ValueError):
    """The archive is switched on, or named, but its settings are missing or invalid."""
