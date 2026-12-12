"""Errors from the services this server calls, and the message Claude sees."""

from __future__ import annotations

from typing import Any


class BackendError(Exception):
    """A downstream service answered with an error."""

    def __init__(self, status: int, code: str, message: str,
                 issues: list[dict[str, Any]] | None = None):
        super().__init__(message)
        self.status, self.code, self.message, self.issues = status, code, message, issues or []


class BackendUnavailable(BackendError):
    def __init__(self, message: str):
        super().__init__(503, "unavailable", message)


class ToolFailure(Exception):
    """What a tool reports back to Claude: plain language, no stack traces."""


def explain(e: BackendError) -> str:
    lines = [e.message]
    for i in e.issues:
        where = f"{i.get('section', 'rule')}: " if i.get("section") else ""
        lines.append(f"- [{i.get('severity', 'error')}] {where}{i.get('message', '')}")
    return "\n".join(lines)
