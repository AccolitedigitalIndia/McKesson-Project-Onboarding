"""The step grammar: parse one numbered step into a `Statement`, and print it back canonically.

Forms (see GRAMMAR.md):

    If <condition> [and <condition> ...], then <action> [and <action> ...].
    If <condition> [or <condition> ...], then <action> [and <action> ...].
    Otherwise, <action> [and <action> ...].
    Always, <action> [and <action> ...].      (only with `match: all`)
    [text of a step that is still open]

Values that contain " and ", " or " or a comma in a list go in double quotes. A value in
square brackets is "unconfirmed": the business has not settled it yet.
"""

from __future__ import annotations

import re

from pydantic import ValidationError

from .errors import RuleParseError
from .models import (
    NO_OPERAND_OPERATORS,
    Action,
    ActionKind,
    Condition,
    Expression,
    Lookup,
    Operand,
    Operator,
    Statement,
)

_IDENT = r"[a-z][a-z0-9_]*"
_IDENT_RE = re.compile(rf"^{_IDENT}$")

FORMS_HELP = (
    "Write each step as 'If <fact> is <value>, then set <outcome> to <value>.' "
    "or 'Otherwise, set <outcome> to <value>.' "
    "(or put the whole step in [ ] while it is still open)."
)

_COND_RE = re.compile(
    rf"^(?P<fact>{_IDENT}) "
    r"(?P<op>is not stated|is not empty|is empty|is not|is one of|is above|is at least|"
    r"is below|is at most|is within|includes|is)(?: (?P<rest>.+))?$"
)
_SET_RE = re.compile(rf"^set (?P<t>{_IDENT}) to (?P<rest>.+)$")
_LIST_ID = r"[a-z0-9]+(?:-[a-z0-9]+)*"
_LOOKUP_RE = re.compile(
    rf"^add the (?P<col>{_IDENT}) in (?P<list>{_LIST_ID}) "
    rf"for (?P<by>{_IDENT}) to (?P<t>{_IDENT})$"
)
_WITHIN_RE = re.compile(rf"^(?P<amount>[0-9]+ (?:days?|months?|years?)) before (?P<ref>{_IDENT})$")
_ADD_RE = re.compile(rf"^add (?P<v>.+) to (?P<t>{_IDENT})$")
_FLAG_RE = re.compile(rf"^flag (?P<t>{_IDENT})$")
_ASSUME_RE = re.compile(rf"^assume (?P<t>{_IDENT}) is (?P<v>.+)$")
_RAISE_RE = re.compile(rf"^raise (?P<t>{_IDENT}) one level$")


# --- scanning helpers --------------------------------------------------------------------


def _check_balanced(s: str, line: int) -> None:
    depth = 0
    in_quote = False
    for ch in s:
        if ch == '"':
            in_quote = not in_quote
        elif not in_quote:
            if ch == "[":
                depth += 1
                if depth > 1:
                    raise RuleParseError("square brackets cannot be nested inside each other", line)
            elif ch == "]":
                depth -= 1
                if depth < 0:
                    raise RuleParseError("a ']' has no matching '['", line)
    if in_quote:
        raise RuleParseError("a double quote is not closed", line)
    if depth != 0:
        raise RuleParseError("a '[' is not closed with ']'", line)


def _scan(s: str, token: str, *, split_all: bool) -> list[int]:
    """Start positions of `token` that sit outside [ ] and quotes."""
    found: list[int] = []
    depth = 0
    in_quote = False
    i = 0
    while i < len(s):
        ch = s[i]
        if ch == '"':
            in_quote = not in_quote
        elif not in_quote:
            if ch == "[":
                depth += 1
            elif ch == "]":
                depth -= 1
            elif depth == 0 and s.startswith(token, i):
                found.append(i)
                if not split_all:
                    return found
                i += len(token)
                continue
        i += 1
    return found


def _split_top(s: str, word: str) -> list[str]:
    sep = f" {word} "
    parts: list[str] = []
    start = 0
    for pos in _scan(s, sep, split_all=True):
        parts.append(s[start:pos])
        start = pos + len(sep)
    parts.append(s[start:])
    return parts


def _whole_bracket(s: str) -> bool:
    """True when the first '[' closes at the very last character."""
    if not (s.startswith("[") and s.endswith("]")):
        return False
    depth = 0
    for i, ch in enumerate(s):
        if ch == "[":
            depth += 1
        elif ch == "]":
            depth -= 1
            if depth == 0:
                return i == len(s) - 1
    return False


# --- operands ----------------------------------------------------------------------------


def parse_operand(raw: str, line: int, what: str = "a value") -> Operand:
    t = raw.strip()
    if not t:
        raise RuleParseError(f"{what} is missing", line)
    if t.startswith("[") and t.endswith("]"):
        inner = t[1:-1].strip()
        if not inner or "[" in inner or "]" in inner or '"' in inner:
            raise RuleParseError(f"the text inside [ ] is empty or has stray brackets: {t}", line)
        return Operand(text=inner, unconfirmed=True)
    if t.startswith('"') and t.endswith('"') and len(t) >= 2:
        inner = t[1:-1]
        if not inner.strip() or '"' in inner:
            raise RuleParseError(f"a quoted value is empty or has a stray quote: {t}", line)
        return Operand(text=inner)
    if any(c in t for c in '[]"'):
        raise RuleParseError(
            f"'{t}': brackets and quotes must wrap the whole value, "
            'for example [T1] or "a and b"',
            line,
        )
    return Operand(text=t)


def render_operand(o: Operand, *, in_list: bool = False) -> str:
    if o.unconfirmed:
        return f"[{o.text}]"
    needs_quote = (
        " and " in o.text
        or " or " in o.text
        or ", then " in o.text
        or (in_list and "," in o.text)
        or any(c in o.text for c in "[]")
    )
    return f'"{o.text}"' if needs_quote else o.text


# --- conditions and actions --------------------------------------------------------------


def _parse_condition(raw: str, line: int) -> Condition:
    m = _COND_RE.match(raw.strip())
    if m is None:
        raise RuleParseError(
            f"I cannot read this condition: '{raw.strip()}'. A condition looks like "
            "'annual_spend is above $20,000,000' (fact names use lowercase letters and "
            "underscores). If a value contains 'and' or 'or', put it in double quotes.",
            line,
        )
    operator = Operator(m["op"])
    rest = m["rest"]
    if operator in NO_OPERAND_OPERATORS:
        if rest is not None:
            raise RuleParseError(f"'{operator.value}' does not take a value: '{raw.strip()}'", line)
        return Condition(fact=m["fact"], operator=operator)
    if rest is None:
        raise RuleParseError(f"'{m['fact']} {operator.value}' needs a value", line)
    if operator is Operator.WITHIN:
        w = _WITHIN_RE.match(rest.strip())
        if w is None:
            raise RuleParseError(
                "'is within' looks like 'exemption_date is within 1 year before evaluation_date' "
                f"(a number of days, months or years, then 'before' and a fact): '{raw.strip()}'",
                line,
            )
        return Condition(
            fact=m["fact"],
            operator=operator,
            operands=[Operand(text=w["amount"]), Operand(text=w["ref"])],
        )
    if operator is Operator.ONE_OF:
        if not _whole_bracket(rest.strip()):
            raise RuleParseError(
                f"'is one of' needs a list in square brackets, like [a, b, c]: '{raw.strip()}'",
                line,
            )
        items = _split_commas(rest.strip()[1:-1])
        return Condition(
            fact=m["fact"],
            operator=operator,
            operands=[parse_operand(i, line, "a list item") for i in items],
        )
    return Condition(fact=m["fact"], operator=operator, operands=[parse_operand(rest, line)])


def _split_commas(s: str) -> list[str]:
    items: list[str] = []
    in_quote = False
    start = 0
    for i, ch in enumerate(s):
        if ch == '"':
            in_quote = not in_quote
        elif ch == "," and not in_quote:
            items.append(s[start:i])
            start = i + 1
    items.append(s[start:])
    return items


def _parse_action(raw: str, line: int) -> Action:
    s = raw.strip()
    if m := _SET_RE.match(s):
        rest = m["rest"]
        for word in ("plus", "minus"):
            parts = _split_top(rest, word)
            if len(parts) > 2:
                raise RuleParseError(f"only one '{word}' is allowed in a step: '{s}'", line)
            if len(parts) == 2:
                other = "minus" if word == "plus" else "plus"
                if len(_split_top(rest, other)) > 1:
                    raise RuleParseError(
                        f"use either 'plus' or 'minus' in a step, not both: '{s}'", line
                    )
                return Action(
                    kind=ActionKind.CALC,
                    target=m["t"],
                    expression=Expression(
                        left=parse_operand(parts[0], line, "the value before 'plus'/'minus'"),
                        op=word,
                        right=parse_operand(parts[1], line, "the value after 'plus'/'minus'"),
                    ),
                )
        return Action(kind=ActionKind.SET, target=m["t"], operand=parse_operand(rest, line))
    if m := _LOOKUP_RE.match(s):
        return Action(
            kind=ActionKind.LOOKUP,
            target=m["t"],
            lookup=Lookup(list_id=m["list"], column=m["col"], by=m["by"]),
        )
    if m := _ADD_RE.match(s):
        return Action(kind=ActionKind.ADD, target=m["t"], operand=parse_operand(m["v"], line))
    if m := _FLAG_RE.match(s):
        return Action(kind=ActionKind.FLAG, target=m["t"])
    if m := _ASSUME_RE.match(s):
        return Action(kind=ActionKind.ASSUME, target=m["t"], operand=parse_operand(m["v"], line))
    if m := _RAISE_RE.match(s):
        return Action(kind=ActionKind.RAISE, target=m["t"])
    raise RuleParseError(
        f"I cannot read this action: '{s}'. An action is one of: 'set <outcome> to <value>', "
        "'add <value> to <outcome>', 'add the <column> in <list> for <fact> to <outcome>', "
        "'flag <name>', 'assume <fact> is <value>', 'raise <outcome> one level'.",
        line,
    )


def _parse_actions(raw: str, line: int) -> list[Action]:
    if not raw.strip():
        raise RuleParseError("the step has no action after 'then'", line)
    return [_parse_action(part, line) for part in _split_top(raw, "and")]


# --- statements --------------------------------------------------------------------------


def parse_statement(text: str, line: int) -> Statement:
    s = text.strip()
    if not s:
        raise RuleParseError("this step is empty", line)
    _check_balanced(s, line)
    body = s[:-1].rstrip() if s.endswith(".") else s
    try:
        if _whole_bracket(body):
            inner = body[1:-1].strip()
            if not inner:
                raise RuleParseError("the [ ] step is empty", line)
            return Statement(kind="unconfirmed", text=inner)
        if not s.endswith("."):
            raise RuleParseError("a step must end with a full stop", line)
        if body.startswith("Otherwise, "):
            return Statement(
                kind="otherwise", actions=_parse_actions(body[len("Otherwise, ") :], line)
            )
        if body.startswith("Always, "):
            return Statement(kind="always", actions=_parse_actions(body[len("Always, ") :], line))
        if body.startswith("If "):
            rest = body[3:]
            hits = _scan(rest, ", then ", split_all=False)
            if not hits:
                raise RuleParseError(
                    "an 'If' step needs ', then' followed by what to do: "
                    "'If <condition>, then <action>.'",
                    line,
                )
            conds_text, actions_text = rest[: hits[0]], rest[hits[0] + len(", then ") :]
            and_parts = _split_top(conds_text, "and")
            or_parts = _split_top(conds_text, "or")
            if len(and_parts) > 1 and len(or_parts) > 1:
                raise RuleParseError(
                    "a step cannot mix 'and' with 'or'. Split it into separate steps.", line
                )
            parts = or_parts if len(or_parts) > 1 else and_parts
            return Statement(
                kind="if",
                join="or" if len(or_parts) > 1 else "and",
                conditions=[_parse_condition(p, line) for p in parts],
                actions=_parse_actions(actions_text, line),
            )
    except ValidationError as exc:
        raise RuleParseError(exc.errors()[0]["msg"], line) from exc
    raise RuleParseError(
        f"this step does not start with 'If', 'Otherwise,' or 'Always,'. {FORMS_HELP}", line
    )


def render_condition(c: Condition) -> str:
    if c.operator in NO_OPERAND_OPERATORS:
        return f"{c.fact} {c.operator.value}"
    if c.operator is Operator.WITHIN:
        return f"{c.fact} {c.operator.value} {c.operands[0].text} before {c.operands[1].text}"
    if c.operator is Operator.ONE_OF:
        items = ", ".join(render_operand(o, in_list=True) for o in c.operands)
        return f"{c.fact} {c.operator.value} [{items}]"
    return f"{c.fact} {c.operator.value} {render_operand(c.operands[0])}"


def render_action(a: Action) -> str:
    match a.kind:
        case ActionKind.SET:
            assert a.operand is not None
            return f"set {a.target} to {render_operand(a.operand)}"
        case ActionKind.CALC:
            assert a.expression is not None
            e = a.expression
            return f"set {a.target} to {render_operand(e.left)} {e.op} {render_operand(e.right)}"
        case ActionKind.ADD:
            assert a.operand is not None
            return f"add {render_operand(a.operand)} to {a.target}"
        case ActionKind.FLAG:
            return f"flag {a.target}"
        case ActionKind.ASSUME:
            assert a.operand is not None
            return f"assume {a.target} is {render_operand(a.operand)}"
        case ActionKind.RAISE:
            return f"raise {a.target} one level"
        case ActionKind.LOOKUP:
            assert a.lookup is not None
            lk = a.lookup
            return f"add the {lk.column} in {lk.list_id} for {lk.by} to {a.target}"


def render_statement(st: Statement) -> str:
    if st.kind == "unconfirmed":
        return f"[{st.text}]"
    actions = " and ".join(render_action(a) for a in st.actions)
    if st.kind == "otherwise":
        return f"Otherwise, {actions}."
    if st.kind == "always":
        return f"Always, {actions}."
    conds = f" {st.join} ".join(render_condition(c) for c in st.conditions)
    return f"If {conds}, then {actions}."
