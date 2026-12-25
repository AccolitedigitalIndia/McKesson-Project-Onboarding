"""List what a person can PLAY or SEE on the tab outside the tasks, and whether the console has it.

Usage: check_playable.py <tab>_nodes.js <100_workflow_v2.sql> <web-internal src dir>

The tab has more than tasks: decision nodes (the outcome a tester picks: "All validations pass", "A validation
fails"), outside events (`ext(...)`: a webhook, a bounce, a timer) and state texts the page shows on a box or a
panel (`status='Validation in progress'`). The console must let a person see each state and fire each outcome. For
every such text the script looks for it in the draft SQL and in the console's source; a text found in neither is a
gap row. Read-only; exit 1 when a gap exists.
"""

from __future__ import annotations

import pathlib
import re
import sys


def main() -> int:
    nodes = open(sys.argv[1], encoding="utf-8").read()
    sql = open(sys.argv[2], encoding="utf-8").read()
    src = " ".join(
        p.read_text(encoding="utf-8", errors="ignore")
        for p in pathlib.Path(sys.argv[3]).rglob("*.ts*")
        if "__tests__" not in p.parts
    )
    norm = lambda t: " ".join(re.sub(r"[^a-z0-9 ]+", " ", t.lower()).split())  # noqa: E731
    hay = norm(sql + " " + src)
    want: list[tuple[str, str]] = []
    # decision outcomes: O('label', ...) inside dec('id', step, 'label', [ ... ])
    for m in re.finditer(r"\bdec\('(\w+)'.*?\n(?=\w|/\*|\Z)", nodes, re.S):
        for o in re.finditer(r"O\('((?:[^'\\]|\\.)*)'", m.group(0)):
            want.append((f"outcome of {m.group(1)}", o.group(1)))
    # outside events
    for m in re.finditer(r"\bext\('(\w+)',\d,'((?:[^'\\]|\\.)*)'", nodes):
        want.append((f"outside event {m.group(1)}", m.group(2).split("\\n")[0]))
    # state texts the page shows
    for m in re.finditer(r"\bstatus\s*=\s*'((?:[^'\\]|\\.)*)'", nodes):
        want.append(("state text", m.group(1)))
    seen: set[str] = set()
    gaps = 0
    for what, text in want:
        text = text.replace("\\'", "'")
        if text in seen:
            continue
        seen.add(text)
        probe = " ".join(norm(text).split()[:3])
        if probe and probe in hay:
            continue
        gaps += 1
        print(f"{what}: {text[:110]}")
    # a step that asks for documents of its own (a rule's list, a fixed type): the tab must name that document
    for m in re.finditer(r"SET documents = '([^']*)'.*?s\.code = '(\w+)'", sql, re.S):
        gaps += 1
        print(f"step {m.group(2)} binds documents {m.group(1)[:70]}: raises upload tasks; is it on the tab? (the tab's documents are each team's own)")
    # a task title that counts documents in one request: the tab has one document per signing request
    for m in set(re.findall(r'"title": "([^"]*\d+ in one[^"]*)"', sql)):
        gaps += 1
        print(f"task title with a batch count: {m[:100]}")
    print(f"\n{gaps} text(s) of the tab found neither in the draft SQL nor in the console")
    return 1 if gaps else 0


if __name__ == "__main__":
    sys.exit(main())
