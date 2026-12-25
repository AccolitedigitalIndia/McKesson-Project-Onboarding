"""The global event actions a release changes: run after the freeze (step 5).

Event actions (`config.event_prerequisite_action`) are shared by every workflow version, and a
release inserts them with ON CONFLICT DO NOTHING. A row the previous release already wrote and this
release changes therefore keeps its OLD content on dev and QA unless this release has its own UPDATE
for it. And a task title in such a row (complete_tasks) must keep the old version's title too, or a
case still on the old version never closes its task: give the new title a new position instead.

Usage: check_release_rows.py <previous release's 100_workflow_v2.sql> <new release's>
Prints each changed row and whether the new release updates it; exit 1 if one is changed and not
updated, or if a complete_tasks title changed in place.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

INSERT_ROW = re.compile(r"^\s*\('([a-z_]+\.[a-z_.]+)', (\d+), '([a-z_]+)', '(\{.*?\})'\)", re.M)
UPDATE_ROW = re.compile(r"^\s*\('([a-z_]+\.[a-z_.]+)', (\d+), '(\{.*?\})'\)", re.M)
TITLE = re.compile(r'"title": "([^"]*)"')


def inserted(sql: str) -> dict[tuple[str, int], tuple[str, str]]:
    rows: dict[tuple[str, int], tuple[str, str]] = {}
    for m in INSERT_ROW.finditer(sql):
        rows.setdefault((m.group(1), int(m.group(2))), (m.group(3), m.group(4)))
    return rows


def updated(sql: str) -> dict[tuple[str, int], str]:
    """The rows of `UPDATE config.event_prerequisite_action ... JOIN (VALUES ...)` blocks."""
    rows: dict[tuple[str, int], str] = {}
    for block in re.split(r"UPDATE config\.event_prerequisite_action", sql)[1:]:
        body = block.split(";", 1)[0]
        for m in UPDATE_ROW.finditer(body):
            rows[(m.group(1), int(m.group(2)))] = m.group(3)
    return rows


def problems(old_sql: str, new_sql: str) -> list[str]:
    old, new, upd = inserted(old_sql), inserted(new_sql), updated(new_sql)
    out: list[str] = []
    for key in sorted(set(old) & set(new)):
        if old[key] == new[key]:
            continue
        event, position = key
        was, now = TITLE.search(old[key][1]), TITLE.search(new[key][1])
        if was and now and was.group(1) != now.group(1):
            out.append(
                f"{event} {position}: the task title changed in place ({was.group(1)!r} -> "
                f"{now.group(1)!r}): keep the old one and add the new title at a new position"
            )
        elif upd.get(key) != new[key][1]:
            out.append(
                f"{event} {position}: changed, but the release has no UPDATE with its new params"
            )
    return out


def main(argv: list[str]) -> int:
    if len(argv) != 3:
        print(__doc__)
        return 2
    old, new = (Path(a).read_text(encoding="utf-8") for a in argv[1:3])
    found = problems(old, new)
    for line in found:
        print(line)
    if not found:
        print("ok: every changed global event action has its UPDATE, and no title changed in place")
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
