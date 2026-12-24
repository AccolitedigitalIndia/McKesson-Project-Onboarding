"""Split a SQL script into single statements, so a migration can run a ``.sql`` file piece by piece.

The database driver refuses several commands in one call, and a function body holds ``;`` of its
own, so a plain ``split(";")`` is wrong. This reads the script once and ends a statement at a ``;``
outside single quotes, double quotes, dollar-quoted bodies (``$$ ... $$``, ``$tag$ ... $tag$``)
and comments.
"""

from __future__ import annotations

import re

_DOLLAR_TAG = re.compile(r"\$([A-Za-z_][A-Za-z_0-9]*)?\$")


def split_statements(script: str) -> list[str]:
    """The statements of ``script`` in order, without their final ``;``; blank ones are dropped."""
    statements: list[str] = []
    start = 0
    i = 0
    n = len(script)
    while i < n:
        c = script[i]
        if c == "-" and script.startswith("--", i):
            end = script.find("\n", i)
            i = n if end == -1 else end + 1
        elif c == "/" and script.startswith("/*", i):
            end = script.find("*/", i + 2)
            i = n if end == -1 else end + 2
        elif c in ("'", '"'):
            end = script.find(c, i + 1)
            while end != -1 and script.startswith(c, end + 1):  # a doubled quote is an escape
                end = script.find(c, end + 2)
            i = n if end == -1 else end + 1
        elif c == "$":
            tag = _DOLLAR_TAG.match(script, i)
            if tag is None:
                i += 1
            else:
                closing = tag.group(0)
                end = script.find(closing, tag.end())
                i = n if end == -1 else end + len(closing)
        elif c == ";":
            _add(statements, script[start:i])
            i += 1
            start = i
        else:
            i += 1
    _add(statements, script[start:])
    return statements


def _add(statements: list[str], raw: str) -> None:
    lines = raw.strip().splitlines()
    # Comment lines before the statement are dropped; a chunk of only comments is not a statement.
    while lines and (not lines[0].strip() or lines[0].strip().startswith("--")):
        lines.pop(0)
    if lines:
        statements.append("\n".join(lines).strip())
