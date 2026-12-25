"""Compare the FLOW of a playback-page tab with the draft workflow SQL: what each task waits for.

Usage: check_flow.py <tab>_nodes.js <100_workflow_v2.sql>

The page draws its flow with `wait(id, step, label, c=>c.flags.a&&c.flags.b, next)` and `fork(id, step, label, [ids])`
nodes. Every task a wait leads to (directly, or through forks and further waits) may start only when all the flags on
that path are set. The script maps each page flag to the draft fact that means the same (FLAG_FACT), finds the like
task in the draft by its title, and checks that the task's conditions (its facts, and the facts those facts are made
of) contain the fact of every flag. A flag the task does not wait for is a flow gap: the console would raise the
task earlier than the page does. Read-only; exit 1 when a gap exists.
"""

from __future__ import annotations

import difflib
import re
import sys

# The page's flags (c.flag('x', ...)) and the draft facts that mean the same. A new flag of the page goes here.
FLAG_FACT = {
    "signin": "step2_done",
    "intake": "intake_classified",
    "hin": "hin_present",
    "credit": "credit_green",
    "mdm": "mdm_green",
    "pricing": "pricing_loaded",
    "gposigned": "gpo_signed",
    "gpoM": "gpo_decl_green",
}

# A fact that can only be true after another one (the steps run in a chain the fact table does not spell out).
IMPLIED = {
    "gpo_signed": {"intake_classified"},  # GPO signs after GPO enrollment, which waits for the classified intake
    # Credit is green only after the Credit review, which waits for the classified intake (the review task itself is
    # checked on its own, so a draft that drops that wait is still reported)
    "credit_green": {"intake_classified"},
}

STR = r"'(?:[^'\\]|\\.)*'"


def parse_page(nodes: str) -> tuple[dict, dict, dict]:
    waits = {
        m.group(1): (re.findall(r"flags\.(\w+)", m.group(2)), m.group(3))
        for m in re.finditer(r"\bwait\('(\w+)',\d+," + STR + r",c=>([^']+?),'(\w+)'", nodes)
    }
    forks = {
        m.group(1): re.findall(r"'(\w+)'", m.group(2))
        for m in re.finditer(r"\bfork\('(\w+)',\d+," + STR + r",\[([^\]]*)\]", nodes)
    }
    tasks = {
        m.group(1): m.group(2).split("\\n")[0].replace("\\'", "'")
        for m in re.finditer(r"\btask\('(\w+)',\d+,'\w+','((?:[^'\\]|\\.)*)'", nodes)
    }
    return waits, forks, tasks


def required_flags(waits: dict, forks: dict, tasks: dict) -> dict[str, set[str]]:
    need: dict[str, set[str]] = {}

    def visit(node: str, flags: frozenset[str], seen: frozenset[str]) -> None:
        if node in seen:
            return
        seen = seen | {node}
        if node in waits:
            own, nxt = waits[node]
            visit(nxt, flags | set(own), seen)
        elif node in forks:
            for child in forks[node]:
                visit(child, flags, seen)
        elif node in tasks and flags:
            need.setdefault(node, set()).update(flags)

    for w in waits:
        visit(w, frozenset(), frozenset())
    return need


def parse_sql(sql: str) -> tuple[dict[str, set[str]], list[tuple[str, set[str]]]]:
    facts = {
        m.group(1): set(re.findall(r'"fact": "(\w+)"', m.group(2)))
        for m in re.finditer(r"^\s*\('(\w+)', '(?:[^']|'')*', '(\{[^']*\})',", sql, re.M)
    }
    for f, more in IMPLIED.items():
        facts.setdefault(f, set()).update(more)
    # each step's start fact: a task of the step can only be raised once the step started
    key_of = dict(re.findall(r"^\s*\('(\w+)', '(S\d+)', '", sql, re.M))
    code_key = {code: key for key, code in key_of.items()}
    starts = dict(re.findall(r"^\s*\('(\w+)', '(?:[^']|'')*', '(\w+)'\),?\s*$", sql, re.M))
    rows = []
    # a block of position-numbered rows ("(1, 'create_task', ...)") names its step after the rows: s.code = 'S05'
    step_after: dict[int, str] = {}
    pending: list[int] = []
    lines = sql.splitlines()
    for i, line in enumerate(lines):
        if re.match(r"^\s*\(\d+, '", line):
            pending.append(i)
        code = re.search(r"s\.code = '(S\d+)'", line)
        if code:
            for j in pending:
                step_after[j] = code.group(1)
            pending = []
    for i, line in enumerate(lines):
        t = re.search(r'"title": "((?:[^"\\]|\\.)*)"', line)
        if not t:
            continue
        head = line.split('"answers"')[0]  # the conditions, not the answers' events
        pos = set(re.findall(r'"fact": "(\w+)"', re.sub(r'\{"not": \{"fact": "\w+"\}\}', "", head)))
        step = re.match(r"^\s*\('(S\d+)',", line)
        code = step.group(1) if step else step_after.get(i)
        if code and code_key.get(code) in starts:
            pos.add(starts[code_key[code]])
        rows.append((t.group(1).replace("''", "'"), pos))
    return facts, rows


def closure(start: set[str], facts: dict[str, set[str]]) -> set[str]:
    out, todo = set(), list(start)
    while todo:
        f = todo.pop()
        if f not in out:
            out.add(f)
            todo.extend(facts.get(f, ()))
    return out


def norm(t: str) -> str:
    t = re.sub(r"\([^)]*\)", "", t.lower())
    return " ".join(re.sub(r"[^a-z0-9]+", " ", t).split())


def like_task(title: str, rows: list[tuple[str, set[str]]]) -> tuple[str, set[str]] | None:
    want = norm(title)
    starts = [r for r in rows if norm(r[0]).startswith(want)]
    if starts:
        return starts[0]
    best = max(rows, key=lambda r: difflib.SequenceMatcher(None, want, norm(r[0])).ratio(), default=None)
    if best and difflib.SequenceMatcher(None, want, norm(best[0])).ratio() >= 0.55:
        return best
    return None


def main() -> int:
    nodes = open(sys.argv[1], encoding="utf-8").read()
    sql = open(sys.argv[2], encoding="utf-8").read()
    waits, forks, tasks = parse_page(nodes)
    facts, rows = parse_sql(sql)
    gaps = 0
    for node, flags in sorted(required_flags(waits, forks, tasks).items()):
        title = tasks[node]
        row = like_task(title, rows)
        if row is None:
            print(f"(no like task in the SQL) {node}: {title[:70]} waits for {sorted(flags)}")
            continue
        have = closure(row[1], facts)
        unknown = sorted(f for f in flags if f not in FLAG_FACT)
        missing = sorted(f for f in flags if f in FLAG_FACT and FLAG_FACT[f] not in have)
        for f in unknown:
            print(f"page flag {f!r} has no fact in FLAG_FACT (add it): {node}")
        if missing:
            gaps += 1
            print(
                f"{node}: {title[:60]!r} -> SQL {row[0][:60]!r}: the page waits for "
                f"{', '.join(missing)} ({', '.join(FLAG_FACT[f] for f in missing)}); the draft does not"
            )
    print(f"\n{gaps} task(s) start earlier in the draft than on the page")
    return 1 if gaps else 0


if __name__ == "__main__":
    sys.exit(main())
