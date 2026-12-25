"""List the answer labels and task titles of a flow tab that the draft workflow SQL does not carry.

Usage: python -I check_labels.py <tab>_nodes.js <draft sql> [more sql files]

The tab (the page) is the specification: a person who answers a task in the Workflow Test Console must
see the words of the tab. A label that is in the tab and not in the SQL is either a difference to fix
(the common case) or a label the tab words longer than the console needs (a trailing "(...)" note);
a person reads the list. Exit status 0 always: it is a report, not a gate.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path


def norm(text: str) -> str:
    text = text.replace("\\'", "'").replace("''", "'").replace("\\n", " ")
    return " ".join(text.lower().split())


def main(argv: list[str]) -> int:
    if len(argv) < 3:
        print(__doc__)
        return 2
    nodes = Path(argv[1]).read_text(encoding="utf-8")
    sql = norm(" ".join(Path(p).read_text(encoding="utf-8") for p in argv[2:]))
    strings = r"((?:[^'\\]|\\.)*)"
    options = re.findall(r"\bO\('" + strings + "'", nodes)
    titles = re.findall(r"\btask\('[^']*',\s*\d+,\s*'[^']*',\s*'" + strings + "'", nodes)
    missing: list[tuple[str, str]] = []
    for kind, items in (("task title", titles), ("answer", options)):
        for item in dict.fromkeys(items):
            text = norm(item)
            short = re.sub(r"\s*\([^)]*\)\s*$", "", text)  # a trailing "(note)" the console may omit
            if text not in sql and short not in sql:
                missing.append((kind, item))
    print(f"{len(titles)} task titles and {len(options)} answers on the tab; {len(missing)} not in the SQL:")
    for kind, item in missing:
        print(f"  [{kind}] {item}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
