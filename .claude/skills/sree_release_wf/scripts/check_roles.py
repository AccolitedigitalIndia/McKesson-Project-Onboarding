"""Compare the role of every task on the tab with the role of the task in the draft SQL.

Usage: check_roles.py <tab>_nodes.js <100_workflow_v2.sql>

The tab names a role for each task (`task(id, step, role, title, ...)`, with `ROLES[role].code`). The draft gives each
task a `"role"`. Names that are the same role (a rename or a persona group) are treated as equal; anything else is
printed as a gap. Read-only; exit 1 when a gap exists.
"""

from __future__ import annotations

import re
import sys

SAME = {
    "sales.account_manager": {"bd.sales_ae", "sales.account_manager"},
    "external.primary": {"primary", "external.primary"},
    "external.persona": {"external.licensing_compliance", "external.accounts_payable", "external.persona"},
    "signer": {"primary", "external.business_operations", "external.credit_signatory", "external.gpo_signatory", "signer"},
}


def main() -> int:
    nodes = open(sys.argv[1], encoding="utf-8").read()
    sql = open(sys.argv[2], encoding="utf-8").read()
    codes = dict(re.findall(r"^ (\w+):\{n:'[^']*',code:'([^']*)'", nodes, re.M))
    tab = []
    for m in re.finditer(r"\btask\('\w+',\d,'(\w+)','((?:[^'\\]|\\.)*)'", nodes):
        tab.append((m.group(2).split("\\n")[0], codes.get(m.group(1), m.group(1))))
    rows = []
    for m in re.finditer(r'"title": "((?:[^"\\]|\\.)*)".*?"role": "([^"]*)"(.*?)\}\'\)', sql):
        rr = re.search(r'"assign_round_robin": "([^"]*)"', m.group(3))
        rows.append((m.group(1).replace("''", "'"), m.group(2), rr.group(1) if rr else None))

    def norm(t: str) -> str:
        return re.sub(r"[^a-z0-9]+", " ", t.lower().replace("\\'", "'")).strip()

    import difflib

    gaps = 0
    unmatched = 0
    for title, code in tab:
        best = max(rows, key=lambda r: difflib.SequenceMatcher(None, norm(title), norm(r[0])).ratio())
        if difflib.SequenceMatcher(None, norm(title), norm(best[0])).ratio() < 0.55:
            unmatched += 1
            print(f"(no task of the SQL is like this one) {code!r}: {title[:80]}")
            continue
        _, role, rr = best
        ok = {code} | SAME.get(code, set())
        if role in ok or (rr and rr in ok):
            continue
        gaps += 1
        print(f"tab {code!r} / SQL {role!r}{' (assigned to ' + rr + ')' if rr else ''}: {title[:80]} -> {best[0][:60]}")
    print(f"\n{gaps} task(s) whose role differs from the tab; {unmatched} tab task(s) with no like task in the SQL")
    return 1 if gaps else 0


if __name__ == "__main__":
    sys.exit(main())
