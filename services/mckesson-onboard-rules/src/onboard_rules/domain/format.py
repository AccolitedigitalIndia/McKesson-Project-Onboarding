"""Rule file format: parse markdown into a typed model and write it back (see FORMAT.md)."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

from .catalog import Catalog, Entry, ValueConversionError, convert_value

KINDS = ("decision rule", "data requirement", "data validation", "list")


class ParseError(ValueError):
    def __init__(
        self, message: str, section: str = "header", line: int | None = None, file: str = "rule"
    ):
        self.message, self.section, self.line, self.file = message, section, line, file
        where = f"{file}, {section} section" + (f", line {line}" if line else "")
        super().__init__(f"{where}: {message}")


@dataclass
class Table:
    headers: list[str] = field(default_factory=list)
    rows: list[list[str]] = field(default_factory=list)


@dataclass
class Pending:
    follow_up: str
    fact: str | None = None
    value: str | None = None
    outcome: str | None = None


@dataclass
class Rule:
    id: str
    name: str
    kind: str
    owner: str
    version: int | None = None
    effective: str | None = None
    source: str | None = None
    source_version: str | None = None
    uses: list[str] = field(default_factory=list)
    produces: list[str] = field(default_factory=list)
    lists: list[str] = field(default_factory=list)
    columns: list[str] = field(default_factory=list)
    pending: list[Pending] = field(default_factory=list)
    what_it_does: str = ""
    statements: list[str] = field(default_factory=list)
    examples: Table = field(default_factory=Table)
    values: Table = field(default_factory=Table)
    notes: str = ""

    @property
    def is_list(self) -> bool:
        return self.kind == "list"

    @property
    def is_copy(self) -> bool:
        return self.source is not None

    @property
    def blocked(self) -> bool:
        return bool(self.pending)

    def pending_fact_names(self) -> set[str]:
        return {p.fact for p in self.pending if p.fact}

    def pending_values(self, outcome: str) -> set[str]:
        return {p.value for p in self.pending if p.value and p.outcome == outcome}

    def one_line(self) -> str:
        return self.what_it_does.split("\n\n")[0].replace("\n", " ").strip()


# ---------- writer ----------


def _flow(items: list[str]) -> str:
    return "[" + ", ".join(items) + "]"


def _table(t: Table) -> list[str]:
    cols = len(t.headers)
    widths = [max([len(t.headers[i])] + [len(r[i]) for r in t.rows] + [3]) for i in range(cols)]

    def row(cells: list[str]) -> str:
        return "| " + " | ".join(c.ljust(widths[i]) for i, c in enumerate(cells)) + " |"

    return [row(t.headers), "| " + " | ".join("-" * w for w in widths) + " |"] + [
        row(r) for r in t.rows
    ]


def write_rule(r: Rule) -> str:
    h = [
        "---",
        f"id: {r.id}",
        f"name: {r.name}",
        f"kind: {r.kind}",
        f"owner: {r.owner}",
        f"version: {r.version if r.version is not None else ''}".rstrip(),
        f"effective: {r.effective or ''}".rstrip(),
    ]
    if r.source:
        h.append(f"source: {r.source}")
        h.append(f"source-version: {r.source_version or ''}".rstrip())
    if r.is_list:
        h.append(f"columns: {_flow(r.columns)}")
    else:
        h.append(f"uses: {_flow(r.uses)}")
        h.append(f"produces: {_flow(r.produces)}")
        if r.lists:
            h.append(f"lists: {_flow(r.lists)}")
    if r.pending:
        h.append("pending:")
        for p in r.pending:
            if p.fact:
                h += [f"  - fact: {p.fact}", f"    follow-up: {p.follow_up}"]
            else:
                h += [
                    f"  - value: {p.value}",
                    f"    outcome: {p.outcome}",
                    f"    follow-up: {p.follow_up}",
                ]
    h.append("---")
    out = h + ["", "## What It Does", "", r.what_it_does.strip(), ""]
    if r.is_list:
        out += ["## Values", ""] + _table(r.values) + [""]
    else:
        out += ["## Rule", ""] + [f"{i}. {s}" for i, s in enumerate(r.statements, 1)] + [""]
        out += ["## Examples", ""] + _table(r.examples) + [""]
    out += ["## Notes", "", r.notes.strip(), ""]
    return "\n".join(out)


# ---------- parser ----------

_SECTION = re.compile(r"^##\s+(.+?)\s*$")
_STMT = re.compile(r"^\s*(\d+)\.\s+(.*\S)\s*$")


def _split_flow(v: str, line: int, file: str) -> list[str]:
    v = v.strip()
    if not (v.startswith("[") and v.endswith("]")):
        raise ParseError(f"expected a list like [a, b] but found '{v}'", "header", line, file)
    inner = v[1:-1].strip()
    return [x.strip() for x in inner.split(",")] if inner else []


def _parse_table(lines: list[tuple[int, str]], section: str, file: str) -> Table:
    rows = [(n, ln.strip()) for n, ln in lines if ln.strip()]
    if len(rows) < 2:
        raise ParseError(
            "the table needs a heading row and a divider row",
            section,
            rows[0][0] if rows else None,
            file,
        )

    def cells(n: int, ln: str) -> list[str]:
        if not (ln.startswith("|") and ln.endswith("|")):
            raise ParseError("table rows must start and end with '|'", section, n, file)
        return [c.strip() for c in ln[1:-1].split("|")]

    t = Table(headers=cells(*rows[0]))
    if not all(re.fullmatch(r":?-{3,}:?", c) for c in cells(*rows[1])):
        raise ParseError(
            "the second table row must be a divider like | --- | --- |", section, rows[1][0], file
        )
    for n, ln in rows[2:]:
        c = cells(n, ln)
        if len(c) != len(t.headers):
            raise ParseError(
                f"this row has {len(c)} cells but the table has {len(t.headers)} columns",
                section,
                n,
                file,
            )
        t.rows.append(c)
    return t


def parse_rule(text: str, catalog: Catalog | None = None, file: str = "rule") -> Rule:
    lines = text.replace("\r\n", "\n").split("\n")
    if not lines or lines[0].strip() != "---":
        raise ParseError("the file must start with a '---' header line", "header", 1, file)
    try:
        end = next(i for i in range(1, len(lines)) if lines[i].strip() == "---")
    except StopIteration:
        raise ParseError("the header is never closed with '---'", "header", 1, file) from None

    fields: dict[str, Any] = {}
    pending: list[Pending] = []
    cur: dict[str, str] | None = None
    in_pending = False
    for i in range(1, end):
        raw = lines[i]
        n = i + 1
        if not raw.strip():
            continue
        if in_pending and raw.startswith(" "):
            s = raw.strip()
            if s.startswith("- "):
                if cur:
                    pending.append(_mk_pending(cur, n, file))
                cur = {}
                s = s[2:]
            if cur is None or ":" not in s:
                raise ParseError(f"cannot read pending line '{s}'", "header", n, file)
            k, v = s.split(":", 1)
            cur[k.strip()] = v.strip()
            continue
        in_pending = False
        if ":" not in raw:
            raise ParseError(f"cannot read header line '{raw.strip()}'", "header", n, file)
        k, v = raw.split(":", 1)
        k, v = k.strip(), v.strip()
        if k == "pending":
            in_pending = True
            continue
        fields[k] = (v, n)
    if cur:
        pending.append(_mk_pending(cur, end, file))

    def get(k: str, required: bool = True) -> str:
        if k not in fields or not fields[k][0]:
            if required:
                raise ParseError(f"the header is missing '{k}'", "header", None, file)
            return ""
        return str(fields[k][0])

    def flow(k: str) -> list[str]:
        return _split_flow(fields[k][0], fields[k][1], file) if k in fields else []

    kind = get("kind")
    if kind not in KINDS:
        raise ParseError(
            f"kind must be one of {', '.join(KINDS)} but is '{kind}'",
            "header",
            fields["kind"][1],
            file,
        )
    version = get("version", False)
    if version and not version.isdigit():
        raise ParseError(
            f"version must be a whole number but is '{version}'",
            "header",
            fields["version"][1],
            file,
        )
    rule = Rule(
        id=get("id"),
        name=get("name"),
        kind=kind,
        owner=get("owner"),
        version=int(version) if version else None,
        effective=get("effective", False) or None,
        source=get("source", False) or None,
        source_version=get("source-version", False) or None,
        uses=flow("uses"),
        produces=flow("produces"),
        lists=flow("lists"),
        columns=flow("columns"),
        pending=pending,
    )
    if rule.is_list and not rule.columns:
        raise ParseError("a list needs a 'columns' field", "header", None, file)

    # sections
    sections: dict[str, list[tuple[int, str]]] = {}
    current: str | None = None
    for i in range(end + 1, len(lines)):
        m = _SECTION.match(lines[i])
        if m:
            current = m.group(1)
            if current in sections:
                raise ParseError(f"the '{current}' section appears twice", current, i + 1, file)
            sections[current] = []
        elif current is not None:
            sections[current].append((i + 1, lines[i]))
        elif lines[i].strip():
            raise ParseError("text found before the first section", "header", i + 1, file)

    def block(name: str) -> str:
        return "\n".join(ln for _, ln in sections.get(name, [])).strip()

    required = ["What It Does", "Values" if rule.is_list else "Rule"]
    if not rule.is_list:
        required.append("Examples")
    for s in required:
        if s not in sections:
            raise ParseError(f"the '{s}' section is missing", s, None, file)
    rule.what_it_does = block("What It Does")
    rule.notes = block("Notes")
    if rule.is_list:
        rule.values = _parse_table(sections["Values"], "Values", file)
    else:
        for n, ln in sections["Rule"]:
            if not ln.strip():
                continue
            m = _STMT.match(ln)
            if m:
                rule.statements.append(m.group(2))
            elif rule.statements and ln.startswith((" ", "\t")):
                rule.statements[-1] += " " + ln.strip()
            else:
                raise ParseError("statements must be numbered like '1. If ...'", "Rule", n, file)
        rule.examples = _parse_table(sections["Examples"], "Examples", file)
    if catalog is not None:
        map_headers(rule, catalog, file)
    return rule


def _mk_pending(d: dict[str, str], line: int, file: str) -> Pending:
    if "follow-up" not in d:
        raise ParseError("a pending entry needs a 'follow-up'", "header", line, file)
    if "fact" in d:
        return Pending(follow_up=d["follow-up"], fact=d["fact"])
    if "value" in d and "outcome" in d:
        return Pending(follow_up=d["follow-up"], value=d["value"], outcome=d["outcome"])
    raise ParseError(
        "a pending entry needs either a 'fact' or a 'value' and 'outcome'", "header", line, file
    )


# ---------- header mapping and typed values ----------


def map_headers(rule: Rule, catalog: Catalog, file: str = "rule") -> list[Entry | str]:
    """Map table headings to catalog entries (by label) or pending fact names (str)."""
    table, section = (rule.values, "Values") if rule.is_list else (rule.examples, "Examples")
    out: list[Entry | str] = []
    for h in table.headers:
        if section == "Examples" and h == table.headers[0]:
            out.append("")  # example name column
            continue
        e = catalog.by_label(h)
        if e is not None:
            out.append(e)
        elif h.lower() in {n.lower() for n in rule.pending_fact_names()}:
            out.append(h)
        else:
            raise ParseError(
                f"the column '{h}' is not a known fact or outcome and is not listed as pending",
                section,
                None,
                file,
            )
    return out


def typed_rows(rule: Rule, catalog: Catalog) -> list[dict[str, Any]]:
    """Examples (or list values) as {column label: typed value}. Pending items stay text."""
    table = rule.values if rule.is_list else rule.examples
    mapped = map_headers(rule, catalog)
    rows = []
    for r in table.rows:
        d: dict[str, Any] = {}
        for h, m, cell in zip(table.headers, mapped, r, strict=True):
            if isinstance(m, Entry):
                extra = rule.pending_values(m.name)
                if m.type in {"choice", "choices"} and extra:
                    parts = [cell] if m.type == "choice" else [c.strip() for c in cell.split(",")]
                    if all(p in extra for p in parts if p):
                        d[h] = cell
                        continue
                try:
                    d[h] = convert_value(m, cell)
                except ValueConversionError:
                    if m.type == "choices" and extra:
                        d[h] = cell  # mix of catalog and pending values: keep text
                    else:
                        raise
            else:
                d[h] = cell
        rows.append(d)
    return rows
