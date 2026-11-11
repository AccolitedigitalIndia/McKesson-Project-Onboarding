"""Errors the evaluate flow raises, each with the HTTP status and a stable `code`.

The messages are plain language and never contain upstream hostnames, driver text or
credentials: they are returned to callers (a Temporal Activity, a BFF) as they are.
"""

from __future__ import annotations

from typing import Any


class DecisionError(Exception):
    status_code = 400
    code = "decision_error"

    def __init__(self, message: str, **extra: Any) -> None:
        super().__init__(message)
        self.message = message
        self.extra = extra

    def body(self) -> dict[str, Any]:
        return {"detail": self.message, "code": self.code, **self.extra}


class RuleNotFound(DecisionError):
    status_code = 404
    code = "rule_not_found"


class NoEffectiveVersion(DecisionError):
    """The rule exists, but no approved version is effective on the requested date."""

    status_code = 404
    code = "no_effective_version"


class UnknownFacts(DecisionError):
    status_code = 422
    code = "unknown_facts"


class RuleUnreadable(DecisionError):
    """The selected version cannot be read or evaluated. The attempt is logged (status error)."""

    status_code = 422
    code = "rule_unreadable"


class UpstreamUnavailable(DecisionError):
    status_code = 503
    code = "upstream_unavailable"


class DecisionNotFound(DecisionError):
    status_code = 404
    code = "decision_not_found"
