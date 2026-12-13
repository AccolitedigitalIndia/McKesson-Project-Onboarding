"""The one error the parser raises: plain language, and a line number where one applies."""

from __future__ import annotations


class RuleParseError(ValueError):
    """A rule file the grammar cannot read.

    `line` is 1-based in the text that was given to `parse_rule`, or None when the
    problem is about the file as a whole (for example a missing section).
    `message` never includes the line number; `str(error)` does.
    """

    def __init__(self, message: str, line: int | None = None) -> None:
        self.message = message
        self.line = line
        super().__init__(f"line {line}: {message}" if line is not None else message)
