"""Reconcile the open items of a playback-page tab with the console (the draft workflow SQL).

Usage: check_open_items.py <tab>_nodes.js <tab>_open_items.txt <100_workflow_v2.sql>

The tab is the source of truth. For every open item (Qn) of the tab it prints the nodes the tab marks and the
task titles of those nodes, and how many `open_question` texts of the SQL name it ("Open item Qn"). It also
lists every Qn the SQL names that is not open on the tab (closed or unknown): those must go. Read-only; exit 1
when something differs.
"""

from __future__ import annotations

import re
import sys


def main() -> int:
    nodes_js, items_txt, sql_path = sys.argv[1:4]
    nodes = open(nodes_js, encoding="utf-8").read()
    items = open(items_txt, encoding="utf-8").read()
    sql = open(sql_path, encoding="utf-8").read()

    open_items: dict[str, list[str]] = {}
    for m in re.finditer(r"id:'(Q\d+)'.*?nodes:\[([^\]]*)\]", items, re.S):
        open_items[m.group(1)] = re.findall(r"'([^']+)'", m.group(2))

    def title(node: str) -> str:
        m = re.search(r"\b(?:task|ext|sys|wait|ev|dec)\('" + re.escape(node) + r"',\d,(?:'[^']*',)?'((?:[^'\\]|\\.)*)'", nodes)
        return (m.group(1).split("\\n")[0] if m else "(not found)")[:90]

    questions = re.findall(r'"open_question": "((?:[^"\\]|\\.)*)"', sql)
    shown = {q: sum(bool(re.search(rf"[Oo]pen [Ii]tem {q}\b", t)) for t in questions) for q in open_items}
    bad = 0
    print(f"{len(open_items)} open items on the tab; {len(questions)} open_question texts in the SQL\n")
    for q, ns in open_items.items():
        print(f"{q}: nodes {ns}")
        for n in ns:
            print(f"     {n}: {title(n)}")
        flag = "" if shown[q] else "   <-- no open_question names it (a task of these nodes must show it; a system node goes in the step text)"
        bad += 0 if shown[q] else 1
        print(f"     open_question texts naming it: {shown[q]}{flag}")
    named = set(re.findall(r"[Oo]pen [Ii]tem (Q\d+)\b", sql))
    stale = sorted(named - set(open_items))
    for q in stale:
        print(f"\n{q} is named in the SQL but is not open on the tab (closed or unknown): remove it")
    bad += len(stale)
    plain = [t[:80] for t in questions if not re.search(r"Open item Q\d+", t)]
    for t in plain:
        print(f"\nopen_question without an open item (a plain note goes into the context 'Note'): {t}")
    bad += len(plain)
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
