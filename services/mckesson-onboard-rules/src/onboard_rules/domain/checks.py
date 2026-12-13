"""Rule checks: pure functions over parsed rules and the catalog. No I/O, no model calls.

Every issue belongs to one category so the API can run them separately:
  syntax        the file reads and every value fits its type
  completeness  facts, outcomes and lists exist; nothing is missing or undeclared
  conflicts     examples contradict each other, or the rule overlaps another rule
  quality       edge cases: boundaries, uncovered outcomes, missing fallback
"""

from __future__ import annotations

import re
from dataclasses import asdict, dataclass, field, replace
from typing import Any

from .catalog import Catalog, Entry, ValueConversionError, convert_value
from .format import ParseError, Rule, map_headers, parse_rule, write_rule

CATEGORIES = ("syntax", "completeness", "conflicts", "quality")


@dataclass(frozen=True)
class Issue:
    severity: str  # "error" | "warning"
    category: str  # one of CATEGORIES
    message: str
    section: str = "header"
    rule_id: str = ""

    def to_dict(self) -> dict[str, str]:
        return asdict(self)


@dataclass
class CheckContext:
    catalog: Catalog
    rules: dict[str, Rule] = field(default_factory=dict)  # OTHER rules and lists, current content
    copies: dict[str, Rule] = field(default_factory=dict)  # approved copies of read-only rules


# ---------- syntax ----------


def parse_text(text: str, catalog: Catalog) -> tuple[Rule | None, list[Issue]]:
    """Parse the file. Returns the rule (or None) and syntax issues, including bad cell values."""
    try:
        rule = parse_rule(text, catalog)
    except ParseError as e:
        msg = e.message + (f" (line {e.line})" if e.line else "")
        return None, [Issue("error", "syntax", msg, e.section)]
    return rule, _value_issues(rule, catalog)


def _value_issues(rule: Rule, catalog: Catalog) -> list[Issue]:
    out: list[Issue] = []
    table, section = (rule.values, "Values") if rule.is_list else (rule.examples, "Examples")
    mapped = map_headers(rule, catalog)
    for ri, row in enumerate(table.rows, 1):
        for h, m, cell in zip(table.headers, mapped, row, strict=True):
            if not isinstance(m, Entry):
                continue
            extra = rule.pending_values(m.name)
            parts = [c.strip() for c in cell.split(",")] if m.type == "choices" else [cell]
            if m.type in {"choice", "choices"} and extra:
                parts = [p for p in parts if p not in extra]
                if not parts:
                    continue
                cell = ", ".join(parts) if m.type == "choices" else parts[0]
            try:
                convert_value(m, cell)
            except ValueConversionError as e:
                out.append(
                    Issue("error", "syntax", f"row {ri}, column '{h}': {e}", section, rule.id)
                )
    if not rule.is_list and not rule.statements:
        out.append(Issue("error", "syntax", "the rule has no numbered statements", "Rule", rule.id))
    return out


# ---------- completeness ----------


def completeness_issues(rule: Rule, ctx: CheckContext) -> list[Issue]:
    cat, rid, out = ctx.catalog, rule.id, []

    def err(msg: str, section: str = "header") -> None:
        out.append(Issue("error", "completeness", msg, section, rid))

    def warn(msg: str, section: str = "header") -> None:
        out.append(Issue("warning", "completeness", msg, section, rid))

    for n in rule.uses:
        if cat.entry(n) is None:
            err(f"'{n}' in uses is not in the data catalog")
    for n in rule.produces:
        if cat.outcomes.get(n) is None:
            err(f"'{n}' in produces is not an outcome in the data catalog")
    for n in rule.columns:
        if cat.entry(n) is None:
            err(f"list column '{n}' is not in the data catalog")
    for ln in rule.lists:
        other = ctx.rules.get(ln)
        if other is None or not other.is_list:
            err(f"the list '{ln}' does not exist")

    for p in rule.pending:
        if p.fact and (p.fact in cat.facts or cat.by_label(p.fact)):
            err(f"pending fact '{p.fact}' is already in the data catalog")
        if p.value:
            o = cat.outcomes.get(p.outcome or "")
            if o is None:
                err(f"pending value '{p.value}' names unknown outcome '{p.outcome}'")
            elif p.value.lower() in (v.lower() for v in o.values):
                err(f"pending value '{p.value}' is already allowed for {o.label}")
    if rule.pending:
        names = ", ".join(p.fact or p.value or "" for p in rule.pending)
        warn(f"this rule is blocked until developers add: {names}")

    if rule.is_list:
        return out

    if len(rule.examples.rows) < 3:
        err(f"the rule needs at least 3 examples but has {len(rule.examples.rows)}", "Examples")
    if not rule.what_it_does.strip():
        warn("the 'What It Does' section is empty", "What It Does")

    joined = " ".join(rule.statements)
    columns = set(rule.examples.headers)
    for n in rule.uses:
        e = cat.entry(n)
        if e is None:
            continue
        if not e.collected:
            warn(f"OnBoard does not collect '{e.label}' at intake", "Rule")
        if e.label not in columns:
            warn(f"the examples never set '{e.label}', which the rule uses", "Examples")
        if not e.mentioned_in(joined):
            warn(f"the header lists '{e.label}' but no statement mentions it", "Rule")

    # missing facts: used in the examples but not declared in the header
    try:
        mapped = map_headers(rule, cat)
    except ParseError:
        return out
    for h, m in zip(rule.examples.headers, mapped, strict=True):
        if not isinstance(m, Entry):
            continue
        declared = rule.produces if m.is_outcome else rule.uses
        if m.name not in declared:
            where = "produces" if m.is_outcome else "uses"
            warn(
                f"the examples use '{m.label}' but the header does not list it in {where}",
                "Examples",
            )
    return out


# ---------- conflicts ----------


def conflict_issues(rule: Rule, ctx: CheckContext) -> list[Issue]:
    out: list[Issue] = []
    rid = rule.id

    if rule.is_copy:
        stored = ctx.copies.get(rid)
        if stored is not None and _plain(stored) != _plain(rule):
            out.append(
                Issue(
                    "error",
                    "conflicts",
                    "this is a read-only copy owned by another team and it has been edited",
                    "header",
                    rid,
                )
            )
    if rule.is_list:
        return out

    try:
        mapped = map_headers(rule, ctx.catalog)
    except ParseError:
        return out
    in_idx = [
        i
        for i, m in enumerate(mapped)
        if (isinstance(m, Entry) and m.name in rule.uses) or (isinstance(m, str) and m)
    ]
    out_idx = [i for i, m in enumerate(mapped) if isinstance(m, Entry) and m.name in rule.produces]
    seen: dict[tuple[str, ...], tuple[str, tuple[str, ...]]] = {}
    for row in rule.examples.rows:
        key = tuple(row[i].strip().lower() for i in in_idx)
        val = tuple(row[i].strip().lower() for i in out_idx)
        if key in seen:
            first = seen[key][0]
            if seen[key][1] != val:
                out.append(
                    Issue(
                        "error",
                        "conflicts",
                        f"examples '{first}' and '{row[0]}' have the same inputs but different "
                        "outcomes",
                        "Examples",
                        rid,
                    )
                )
            else:
                out.append(
                    Issue(
                        "warning",
                        "conflicts",
                        f"examples '{first}' and '{row[0]}' are duplicates",
                        "Examples",
                        rid,
                    )
                )
        seen.setdefault(key, (row[0], val))

    # overlap with other rules: same outcome decided from the same facts
    for other in ctx.rules.values():
        if other.id == rid or other.is_list:
            continue
        shared_out = set(rule.produces) & set(other.produces)
        shared_in = set(rule.uses) & set(other.uses)
        if shared_out and shared_in:
            out.append(
                Issue(
                    "warning",
                    "conflicts",
                    f"may overlap with rule '{other.id}': both decide "
                    f"{', '.join(sorted(shared_out))} "
                    f"from {', '.join(sorted(shared_in))}. Check they cannot disagree.",
                    "header",
                    rid,
                )
            )
    return out


def _plain(r: Rule) -> str:
    return write_rule(replace(r, version=None, effective=None))


# ---------- quality (edge cases) ----------

_NUM = re.compile(r"\$?\s?(\d[\d,]*(?:\.\d+)?)\s*(million|billion|thousand|[mbk])?\b", re.I)
_MULT = {"million": 1e6, "m": 1e6, "billion": 1e9, "b": 1e9, "thousand": 1e3, "k": 1e3}


def _numbers(statement: str) -> list[float]:
    out = []
    for m in _NUM.finditer(statement):
        n = float(m.group(1).replace(",", ""))
        out.append(n * _MULT.get((m.group(2) or "").lower(), 1))
    return out


def _fmt(entry: Entry, n: float) -> str:
    n = int(n) if float(n).is_integer() else n
    return f"${n:,}" if entry.type == "money" else f"{n:,}"


def quality_issues(rule: Rule, ctx: CheckContext) -> list[Issue]:
    out: list[Issue] = []
    rid = rule.id
    if rule.is_list:
        return out

    def warn(msg: str, section: str) -> None:
        out.append(Issue("warning", "quality", msg, section, rid))

    try:
        mapped = map_headers(rule, ctx.catalog)
    except ParseError:
        return out
    headers = rule.examples.headers

    # boundary values: a threshold in a statement needs examples on and around it
    numeric = [
        (i, m)
        for i, m in enumerate(mapped)
        if isinstance(m, Entry) and not m.is_outcome and m.type in {"number", "money"}
    ]
    warned: set[str] = set()
    for stmt in rule.statements:
        for i, entry in numeric:
            if not entry.mentioned_in(stmt):
                continue
            values: list[float] = []
            for row in rule.examples.rows:
                try:
                    v = convert_value(entry, row[i])
                except ValueConversionError:
                    continue
                if v is not None:
                    values.append(float(v))
            for t in _numbers(stmt):
                label = f"{entry.label}:{t}"
                if label in warned:
                    continue
                if not any(abs(v - t) < 1e-9 for v in values):
                    warned.add(label)
                    warn(
                        f"no example has {entry.label} exactly {_fmt(entry, t)}. Add one on "
                        "the boundary so the edge is tested.",
                        "Examples",
                    )
                elif not any(v > t for v in values) or not any(v < t for v in values):
                    warned.add(label)
                    warn(
                        f"the examples for {entry.label} do not go both above and below "
                        f"{_fmt(entry, t)}.",
                        "Examples",
                    )

    # every outcome value the statements mention should appear in an example
    for i, m in enumerate(mapped):
        if not (isinstance(m, Entry) and m.is_outcome and m.name in rule.produces):
            continue
        shown = {c.strip().lower() for row in rule.examples.rows for c in row[i].split(",")}
        for v in m.values:
            if v.lower() in " ".join(rule.statements).lower() and v.lower() not in shown:
                warn(
                    f"no example produces '{v}' for {m.label}, though a statement mentions it.",
                    "Examples",
                )

    names = [row[0].strip().lower() for row in rule.examples.rows]
    for n in sorted({n for n in names if names.count(n) > 1}):
        warn(f"two examples are both named '{n}'. Give each a distinct name.", "Examples")

    if rule.kind == "decision rule" and rule.statements:
        last = rule.statements[-1].lower()
        if not last.startswith(("otherwise", "else", "in all other", "if none")):
            warn(
                "the last statement is not a fallback (for example 'Otherwise, ...'). "
                "Say what happens when no statement applies.",
                "Rule",
            )
    if not rule.notes.strip():
        warn("the Notes section is empty. Record the source and any assumptions.", "Notes")
    if not headers:
        warn("the examples table has no columns", "Examples")
    return out


# ---------- runners ----------

RUNNERS = {
    "completeness": completeness_issues,
    "conflicts": conflict_issues,
    "quality": quality_issues,
}


def run(
    text: str, ctx: CheckContext, categories: tuple[str, ...] = CATEGORIES
) -> tuple[Rule | None, list[Issue]]:
    """Parse, then run the chosen categories. If the file cannot be read, only syntax issues
    come back because the other checks need a parsed rule."""
    rule, issues = parse_text(text, ctx.catalog)
    if rule is None:
        return None, issues
    if "syntax" not in categories:
        issues = []
    for cat in categories:
        runner = RUNNERS.get(cat)
        if runner:
            issues += runner(rule, ctx)
    return rule, issues


def split(issues: list[Issue]) -> tuple[list[Issue], list[Issue]]:
    return (
        [i for i in issues if i.severity == "error"],
        [i for i in issues if i.severity == "warning"],
    )


def touched(rule: Rule) -> dict[str, Any]:
    return {"uses": rule.uses, "produces": rule.produces, "lists": rule.lists}
