"""Check that a rule works: read the markdown, extract the test cases from its Examples, run them.

    python verify.py path/to/rule.md      a rule file (lists it reads come from the rule service)
    python verify.py monitored-path       a rule in the rule service, by id
    python verify.py --all                every rule in the rule service
    python verify.py --all --seed         the same from the seed files (no service needed)

Exit code 0 only if every rule checked is verified.
"""

from __future__ import annotations

import sys
from pathlib import Path

from live.engine import RuleSet, verify
from onboard_rules.domain.format import parse_rule


def show(v: dict, detail: bool) -> None:
    print(f"{v['verdict'].upper():10} {v['rule_id']}  (v{v['version']}, {v['kind']})")
    if v["verdict"] == "cannot_run":
        print(f"           {v['reason']}")
        return
    print(f"           {v['summary']}")
    if detail:
        print(f"           {v['how_statements_combine']}:")
        for s in v["statements"]:
            print(f"             {s['statement']}. {s['text']}")
            print(
                f"                cel: {s['cel'] or '(no condition)'}   -> {s['read_as'].split(' THEN ', 1)[1]}"
            )
            for n in s["notes"]:
                print(f"                note: {n}")
        print("           examples:")
    for e in v["examples"]:
        if detail or not e["pass"]:
            mark = "ok  " if e["pass"] else "FAIL"
            print(
                f"             {mark} {e['example']}: expected {e['expected']} got {e['got']} (statement {e['decided_by']})"
            )


def main() -> int:
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    rs = RuleSet.from_seed() if "--seed" in sys.argv else RuleSet.load()
    if "--all" in sys.argv:
        ids = rs.runnable_ids()
    elif args and Path(args[0]).is_file():
        text = Path(args[0]).read_text(encoding="utf-8")
        rule = parse_rule(text)
        rs = RuleSet(
            {**rs.texts, rule.id: text}, f"{args[0]} (lists from: {rs.source})", rs.catalog
        )
        ids = [rule.id]
    elif args:
        if args[0] not in rs.texts:
            print(f"No rule '{args[0]}'. Rules: {', '.join(rs.runnable_ids())}")
            return 2
        ids = [args[0]]
    else:
        print(__doc__)
        return 2
    print(f"rules from: {rs.source}\n")
    verdicts = [verify(i, rs) for i in ids]
    for v in verdicts:
        show(v, detail=len(ids) == 1 or "-v" in sys.argv)
    good = sum(v["verdict"] == "verified" for v in verdicts)
    if len(ids) > 1:
        print(f"\n{good} of {len(ids)} rules verified.")
    return 0 if good == len(ids) else 1


if __name__ == "__main__":
    sys.exit(main())
