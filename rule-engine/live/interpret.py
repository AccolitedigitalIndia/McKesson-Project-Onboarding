"""Read the plain-English statements of a live rule into something that can be run.

Input is the rule markdown exactly as the rule service stores it (services/mckesson-onboard-rules, FORMAT.md),
parsed by the service's own parser. Nothing here guesses: a statement is understood only through the data
catalog. A fact is recognised by its catalog label or alias, a value by the fact's type and allowed values,
an outcome value by the outcome's allowed values. Anything else raises CannotRead, with the reason.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from datetime import date
from typing import Any

from onboard_rules.domain.catalog import (
    US_STATES,
    Catalog,
    Entry,
    ValueConversionError,
    convert_value,
)
from onboard_rules.domain.format import Rule


class CannotRead(Exception):
    """A statement the engine will not run, because it cannot be sure what it means."""

    def __init__(self, step: int, text: str, reason: str) -> None:
        self.step, self.text, self.reason = step, text, reason
        super().__init__(f"statement {step} cannot be read: {reason} ('{text}')")


class _No(Exception):
    """Internal: this reading does not fit (reason in args[0])."""


# ---------- the compiled form ----------


@dataclass(frozen=True)
class Cond:
    fact: str  # catalog name
    op: str  # true | eq | ne | in | nin | gt | ge | lt | le | stated | within
    value: Any = None
    other: str | None = None  # `within`: the fact the window ends at
    months: int = 0  # `within`: window length in months (days if `days` is set)
    days: int = 0

    def show(self) -> str:
        if self.op == "true":
            return f"{self.fact} is yes"
        if self.op == "stated":
            return f"{self.fact} is given"
        if self.op == "within":
            span = f"{self.days} days" if self.days else f"{self.months} months"
            return f"{self.fact} is within {span} before {self.other}"
        sym = {
            "eq": "=",
            "ne": "≠",
            "in": "is one of",
            "nin": "is none of",
            "gt": ">",
            "ge": "≥",
            "lt": "<",
            "le": "≤",
        }
        v = self.value
        if isinstance(v, tuple):
            v = f"[{len(v)} values]" if len(v) > 8 else "[" + ", ".join(map(_fmt, v)) + "]"
        else:
            v = _fmt(v)
        return f"{self.fact} {sym[self.op]} {v}"

    @property
    def window(self) -> str:
        """Name of the variable holding the start of a `within` window (worked out per case, see engine)."""
        return f"{self.fact}__before__{self.other}"

    def facts(self) -> set[str]:
        return {self.fact, self.other} if self.other else {self.fact}

    def cel(self, mode: str = "plain") -> str:
        """The condition as a CEL expression over the case facts `f`.

        plain:    the comparison itself
        sure:     true only if the fact was given and the comparison holds
        possible: true if the comparison holds or the fact was not given (it could still hold)
        """
        v = f"f.{self.fact}"
        if self.op == "stated":
            return f"has({v})"
        if self.op == "within":
            plain = f"{v} >= w.{self.window} && {v} <= f.{self.other}"
            given = f"has({v}) && has(f.{self.other})"
        else:
            sym = {"eq": "==", "ne": "!=", "gt": ">", "ge": ">=", "lt": "<", "le": "<="}
            if self.op == "true":
                plain = f"{v} == true"
            elif self.op in ("in", "nin"):
                inside = f"{v} in [{', '.join(_lit(x) for x in self.value)}]"
                plain = inside if self.op == "in" else f"!({inside})"
            else:
                plain = f"{v} {sym[self.op]} {_lit(self.value)}"
            given = f"has({v})"
        if mode == "plain":
            return plain
        return f"({given} && {plain})" if mode == "sure" else f"(!({given}) || ({plain}))"


@dataclass(frozen=True)
class Group:
    join: str  # and | or
    items: tuple[Any, ...]  # Cond or Group

    def show(self) -> str:
        return "(" + f" {self.join.upper()} ".join(i.show() for i in self.items) + ")"

    def facts(self) -> set[str]:
        return set().union(*(i.facts() for i in self.items))

    def cel(self, mode: str = "plain") -> str:
        op = " && " if self.join == "and" else " || "
        return "(" + op.join(i.cel(mode) for i in self.items) + ")"


@dataclass(frozen=True)
class Effect:
    outcome: str
    mode: str  # set | add | lookup
    value: Any = None  # set: the value; add: tuple of values
    list_id: str | None = None  # lookup
    key_fact: str | None = None  # lookup: the fact the list is read by

    def show(self) -> str:
        if self.mode == "set":
            return f"{self.outcome} = {_fmt(self.value)}"
        if self.mode == "add":
            return f"add {', '.join(self.value)} to {self.outcome}"
        return f"add to {self.outcome} what the list '{self.list_id}' gives for {self.key_fact}"


@dataclass(frozen=True)
class Step:
    n: int
    text: str
    head: str  # if | otherwise | always
    cond: Any  # Cond | Group | None
    effects: tuple[Effect, ...]
    notes: tuple[str, ...] = ()

    def show(self) -> str:
        when = {"otherwise": "OTHERWISE", "always": "ALWAYS"}.get(
            self.head
        ) or f"IF {self.cond.show()}"
        return f"{when} THEN {'; '.join(e.show() for e in self.effects)}"

    def cel(self, mode: str = "plain") -> str | None:
        """The statement's condition as CEL; None for Otherwise and Always, which have no condition."""
        return self.cond.cel(mode) if self.cond is not None else None


@dataclass
class Compiled:
    rule: Rule
    steps: list[Step] = field(default_factory=list)

    @property
    def collects(self) -> bool:
        """data requirement: every statement that applies counts. Otherwise the first one wins."""
        return self.rule.kind == "data requirement"


def _lit(v: Any) -> str:
    """A value as a CEL literal: true/false, a number, or a quoted string."""
    return json.dumps(v.isoformat() if isinstance(v, date) else v)


def _fmt(v: Any) -> str:
    if isinstance(v, bool):
        return "yes" if v else "no"
    if isinstance(v, int | float):
        return f"{v:,}"
    return str(v)


# ---------- finding facts and values in text ----------

_NUM_WORDS = {
    w: i
    for i, w in enumerate(
        "zero one two three four five six seven eight nine ten eleven twelve".split()
    )
}
_FILLER = re.compile(r"^(the customer is (an?|the) |the customer |the |an? )?$", re.I)
_COMPARE = [
    (r"(?:more than|greater than|above|over)", "gt"),
    (r"(?:at least|no less than)", "ge"),
    (r"(?:less than|fewer than|below|under)", "lt"),
    (r"(?:at most|no more than)", "le"),
]
_NEG = re.compile(r"\b(not|no|never|don't|cannot|can't)\b", re.I)
_STOP = {
    "the",
    "for",
    "and",
    "with",
    "from",
    "that",
    "this",
    "are",
    "ask",
    "use",
    "is",
    "of",
    "on",
    "at",
    "to",
    "a",
    "an",
}


def _term_re(term: str) -> re.Pattern[str]:
    """The term as whole words, any spacing, singular or plural (`owners` also finds `owner`)."""
    words = [re.escape(w) for w in term.lower().split()]
    words[-1] = (words[-1][:-1] if words[-1].endswith("s") else words[-1]) + "s?"
    return re.compile(r"(?<![\w-])" + r"\s+".join(words) + r"(?![\w-])", re.I)


def _mention(text: str, entries: list[Entry]) -> tuple[Entry, int, int] | None:
    """The catalog entry named first in the text; if two start at the same place, the longer name."""
    best: tuple[int, int, Entry, int] | None = None
    for e in entries:
        for term in e.terms():
            m = _term_re(term).search(text)
            if m and (best is None or (m.start(), -(m.end() - m.start())) < (best[0], best[1])):
                best = (m.start(), -(m.end() - m.start()), e, m.end())
    return (best[2], best[0], best[3]) if best else None


def _value(e: Entry, text: str) -> Any:
    t = text.strip().strip(".")
    if e.type in {"number", "money"} and t.lower() in _NUM_WORDS:
        return _NUM_WORDS[t.lower()]
    try:
        v = convert_value(e, t)
    except ValueConversionError as exc:
        raise _No(str(exc)) from None
    if v is None:
        raise _No(f"no value given for {e.label}")
    return v


def _values(e: Entry, text: str) -> tuple[Any, ...]:
    parts = [p for p in re.split(r"\s*,\s*(?:or\s+)?|\s+or\s+", text.strip()) if p]
    return tuple(_value(e, p) for p in parts)


def _rest(e: Entry, rest: str, facts: list[Entry]) -> Cond:
    """What follows the fact's name: nothing, `is yes`, `is not X`, `is more than N`, `is A or B`..."""
    r = rest.strip()
    if not r:
        if e.type != "yes/no":
            raise _No(f"'{e.label}' is named but no value is given, and it is not a yes/no fact")
        return Cond(e.name, "true")
    m = re.match(r"^(?:is|are)\s+(.+)$", r, re.I)
    if not m:
        raise _No(f"after '{e.label}' I expected 'is ...' but found '{r}'")
    body = m.group(1).strip()
    low = body.lower()

    w = re.match(r"^within\s+(\w+)\s+(day|week|month|year)s?\s+(?:before|of)\s+(.+)$", low)
    if w:
        if e.type != "date":
            raise _No(f"'{e.label}' is not a date, so 'within ...' does not apply")
        n = _NUM_WORDS.get(w.group(1), None)
        n = int(w.group(1)) if n is None and w.group(1).isdigit() else n
        other = _mention(w.group(3), [f for f in facts if f.type == "date" and f.name != e.name])
        if n is None or other is None:
            raise _No(f"cannot read the time window in '{body}'")
        unit = w.group(2)
        months = n * {"month": 1, "year": 12}.get(unit, 0)
        days = n * {"day": 1, "week": 7}.get(unit, 0)
        return Cond(e.name, "within", other=other[0].name, months=months, days=days)

    if e.type == "state" and re.match(r"^any of the (50|fifty) states", low):
        allowed = [s for s in US_STATES if s != "Puerto Rico"]
        if "district of columbia" not in low:
            allowed.remove("District of Columbia")
        return Cond(e.name, "in", tuple(allowed))

    for pat, op in _COMPARE:
        c = re.match(rf"^{pat}\s+(.+)$", low)
        if c:
            if e.type not in {"number", "money"}:
                raise _No(f"'{e.label}' is not a number, so it cannot be compared with '{body}'")
            return Cond(e.name, op, _value(e, body[c.start(1) :]))

    neg = low.startswith("not ")
    vals = _values(e, body[4:] if neg else body)
    if len(vals) == 1:
        return Cond(e.name, "ne" if neg else "eq", vals[0])
    return Cond(e.name, "nin" if neg else "in", vals)


def _atom(text: str, facts: list[Entry]) -> Any:
    t = text.strip()
    # "an existing customer with more than 1 owner": two conditions
    if " with " in t:
        left, right = t.split(" with ", 1)
        try:
            return Group("and", (_atom(left, facts), _atom(right, facts)))
        except _No:
            pass
    # "more than 1 owner": the comparison comes before the fact
    for pat, op in [*_COMPARE, (r"exactly", "eq")]:
        c = re.match(rf"^{pat}\s+(\S+)\s+(.+)$", t, re.I)
        if c:
            hit = _mention(c.group(2), facts)
            if (
                hit
                and hit[1] == 0
                and hit[2] == len(c.group(2))
                and hit[0].type in {"number", "money"}
            ):
                return Cond(hit[0].name, op, _value(hit[0], c.group(1)))
    hit = _mention(t, facts)
    if hit is None:
        raise _No(f"no fact from the rule's 'uses' is named in '{t}'")
    e, start, end = hit
    if not _FILLER.match(t[:start]):
        raise _No(f"I do not understand '{t[:start].strip()}' before '{e.label}'")
    try:
        return _rest(e, t[end:], facts)
    except _No:
        # "A is yes or B is yes": two full conditions joined by or
        parts = re.split(r"\s+or\s+", t)
        if len(parts) > 1 and all(_mention(p, facts) for p in parts):
            return Group("or", tuple(_atom(p, facts) for p in parts))
        raise


def _conditions(text: str, facts: list[Entry]) -> tuple[Any, list[str]]:
    notes: list[str] = []
    main, *alts = re.split(r",\s+or\s+", text)
    atoms = [_atom(a, facts) for a in re.split(r"\s+and\s+", main)]
    if alts:
        # "A and B, or C" is read as A and (B or C): the alternative belongs to the condition before it
        alt = [_cond_and(a, facts) for a in alts]
        atoms[-1] = Group("or", (atoms[-1], *alt))
        if len(atoms) > 1:
            notes.append(
                "', or' is read as an alternative to the condition just before it: A and (B or C)"
            )
    return (atoms[0] if len(atoms) == 1 else Group("and", tuple(atoms))), notes


def _cond_and(text: str, facts: list[Entry]) -> Any:
    atoms = [_atom(a, facts) for a in re.split(r"\s+and\s+", text)]
    return atoms[0] if len(atoms) == 1 else Group("and", tuple(atoms))


# ---------- what a statement does ----------


def _words(s: str) -> set[str]:
    return {w for w in re.findall(r"[a-z]+", s.lower()) if len(w) > 2 and w not in _STOP}


def _find_values(e: Entry, text: str) -> list[str]:
    """The outcome's allowed values named in the text (a value inside a longer one counts once)."""
    found: list[tuple[int, int, str]] = []
    for v in e.values:
        for m in re.finditer(
            r"(?<![\w-])" + r"\s+".join(map(re.escape, v.split())) + r"(?![\w-])", text, re.I
        ):
            found.append((m.start(), m.end(), v))
    keep = [
        f
        for f in found
        if not any(
            o is not f and o[0] <= f[0] and f[1] <= o[1] and (o[1] - o[0]) > (f[1] - f[0])
            for o in found
        )
    ]
    out: list[str] = []
    for _, _, v in sorted(keep):
        if v not in out:
            out.append(v)
    return out


def _effects(text: str, rule: Rule, cat: Catalog, lists: dict[str, Rule]) -> list[Effect]:
    outs = [cat.outcomes[o] for o in rule.produces if o in cat.outcomes]
    if not outs:
        raise _No("the rule produces no outcome the catalog knows")
    if len(outs) > 1:
        named = [o for o in outs if _mention(text, [o])]
        if len(named) != 1:
            raise _No("the rule has several outcomes and the statement does not name exactly one")
        outs = named
    o = outs[0]
    low = text.lower()

    if o.type == "yes/no":
        m = re.search(r"\b(?:is|are)\s+(yes|no)\s*$", low)
        if m:
            return [Effect(o.name, "set", m.group(1) == "yes")]
        if not (_words(text) & set().union(*(_words(t) for t in o.terms()))):
            raise _No(f"the statement does not seem to be about '{o.label}'")
        return [Effect(o.name, "set", not _NEG.search(low))]

    if o.type == "choice":
        vals = _find_values(o, text)
        if len(vals) == 1:
            return [Effect(o.name, "set", vals[0])]
        if not vals and "None" in o.values and _NEG.search(low):
            return [Effect(o.name, "set", "None")]
        raise _No(
            f"expected exactly one value of '{o.label}' ({', '.join(o.values)}) but found "
            + (", ".join(vals) if vals else "none")
        )

    if o.type == "choices":
        effs: list[Effect] = []
        for lid in rule.lists:
            lst = lists.get(lid)
            if lst is None:
                raise _No(f"the list '{lid}' is not available")
            if _term_re(lst.name).search(text):
                keys = [c for c in lst.columns if c in cat.facts and c in rule.uses]
                if o.name not in lst.columns or len(keys) != 1:
                    raise _No(f"cannot tell how to read the list '{lst.name}' for '{o.label}'")
                effs.append(Effect(o.name, "lookup", list_id=lid, key_fact=keys[0]))
        vals = _find_values(o, text)
        if vals:
            effs.append(Effect(o.name, "add", tuple(vals)))
        if not effs:
            raise _No(f"the statement names no value of '{o.label}' and no list")
        return effs

    raise _No(f"outcomes of type '{o.type}' cannot be set yet")


# ---------- a whole rule ----------


def compile_rule(rule: Rule, cat: Catalog, lists: dict[str, Rule]) -> Compiled:
    if rule.is_list:
        raise CannotRead(0, rule.id, "this is a list (a table other rules read), not a rule to run")
    if rule.pending:
        raise CannotRead(0, rule.id, "the rule has pending catalog entries, so it must not run yet")
    unknown = [u for u in rule.uses if cat.entry(u) is None]
    if unknown:
        raise CannotRead(
            0, rule.id, f"the header uses names the catalog does not have: {', '.join(unknown)}"
        )
    facts = [cat.entry(u) for u in rule.uses]  # a used name may be another rule's outcome
    out = Compiled(rule)
    for n, text in enumerate(rule.statements, start=1):
        s = text.strip().rstrip(".")
        try:
            if re.match(r"^otherwise\b", s, re.I):
                step = Step(
                    n,
                    text,
                    "otherwise",
                    None,
                    tuple(
                        _effects(re.sub(r"^otherwise,?\s*", "", s, flags=re.I), rule, cat, lists)
                    ),
                )
            elif re.match(r"^always\b", s, re.I):
                step = Step(
                    n,
                    text,
                    "always",
                    None,
                    tuple(_effects(re.sub(r"^always,?\s*", "", s, flags=re.I), rule, cat, lists)),
                )
            elif m := re.match(r"^for every\s+(.+?),\s+(.+)$", s, re.I):
                hit = _mention(m.group(1), facts)
                if hit is None:
                    raise _No(f"no fact from 'uses' is named in 'for every {m.group(1)}'")
                step = Step(
                    n,
                    text,
                    "if",
                    Cond(hit[0].name, "stated"),
                    tuple(_effects(m.group(2), rule, cat, lists)),
                )
            elif re.match(r"^if\s", s, re.I):
                body = s[3:]
                cuts = [m.start() for m in re.finditer(r",\s+(?!or\s)", body)]
                if not cuts:
                    raise _No(
                        "an 'If' statement needs a comma between the condition and what happens"
                    )
                cond, notes = _conditions(body[: cuts[-1]], facts)
                step = Step(
                    n,
                    text,
                    "if",
                    cond,
                    tuple(_effects(body[cuts[-1] + 1 :], rule, cat, lists)),
                    tuple(notes),
                )
            else:
                raise _No("a statement must start with If, Otherwise, Always or For every")
        except _No as exc:
            raise CannotRead(n, text, exc.args[0]) from None
        out.steps.append(step)
    return out


def parse_date(v: Any) -> date | None:
    if isinstance(v, date):
        return v
    try:
        return date.fromisoformat(str(v))
    except ValueError:
        return None
