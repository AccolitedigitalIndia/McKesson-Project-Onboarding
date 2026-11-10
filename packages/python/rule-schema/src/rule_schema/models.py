"""Pydantic models for a parsed rule. See GRAMMAR.md for the text format they come from.

The models hold everything the writer needs to print the rule back, so
`write_rule(parse_rule(text))` is stable (round-trip).

`Condition` and `Action` are the authoring-level structure of one numbered step. They are
deliberately engine-neutral: WI-14 decides the executable form the decision service uses.
"""

from __future__ import annotations

from datetime import date
from enum import StrEnum
from typing import Literal

from pydantic import BaseModel, ConfigDict, field_validator, model_validator


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Operand(_Model):
    """A value written in a step, for example `$300,000`, `yes` or `[T1]`.

    `unconfirmed` is true when it was written in square brackets: the business has not
    confirmed the value yet. The text is kept without the brackets.
    """

    text: str
    unconfirmed: bool = False

    @field_validator("text")
    @classmethod
    def _not_empty(cls, v: str) -> str:
        if not v.strip():
            raise ValueError("a value cannot be empty")
        return v


class Operator(StrEnum):
    IS = "is"
    IS_NOT = "is not"
    ABOVE = "is above"
    AT_LEAST = "is at least"
    BELOW = "is below"
    AT_MOST = "is at most"
    ONE_OF = "is one of"
    INCLUDES = "includes"
    NOT_STATED = "is not stated"
    EMPTY = "is empty"
    NOT_EMPTY = "is not empty"
    # `<fact> is within <n> days|months|years before <other_fact>`; operands: [duration, other fact]
    WITHIN = "is within"


# Operators that take no value / a list of values / two values; every other operator takes one.
NO_OPERAND_OPERATORS = frozenset({Operator.NOT_STATED, Operator.EMPTY, Operator.NOT_EMPTY})


class Condition(_Model):
    """`<fact> <operator> <value>`, for example `est_drug_spend is above $300,000`."""

    fact: str
    operator: Operator
    operands: list[Operand] = []

    @model_validator(mode="after")
    def _operand_count(self) -> Condition:
        n = len(self.operands)
        op = self.operator
        if op in NO_OPERAND_OPERATORS:
            if n != 0:
                raise ValueError(f"'{op.value}' takes no value")
        elif op is Operator.ONE_OF:
            if n < 1:
                raise ValueError("'is one of' needs at least one value")
        elif op is Operator.WITHIN:
            if n != 2:
                raise ValueError("'is within' needs a length of time and a fact to count back from")
        elif n != 1:
            raise ValueError(f"'{op.value}' takes exactly one value")
        return self


class ActionKind(StrEnum):
    SET = "set"  # set <outcome> to <value>
    CALC = "calc"  # set <outcome> to <left> plus|minus <right>
    ADD = "add"  # add <value> to <outcome>
    FLAG = "flag"  # flag <name>
    ASSUME = "assume"  # assume <fact> is <value>
    RAISE = "raise"  # raise <outcome> one level
    LOOKUP = "lookup"  # add the <column> in <list> for <fact> to <outcome>


class Expression(_Model):
    """`<left> plus <right>` or `<left> minus <right>` (dates plus a duration, list minus list)."""

    left: Operand
    op: Literal["plus", "minus"]
    right: Operand


class Lookup(_Model):
    """Values taken from a list rule: the `column` of the row whose key matches fact `by`."""

    list_id: str  # the id of a rule of kind `list`
    column: str  # one of that list's `columns`
    by: str  # the fact whose value picks the row


class Action(_Model):
    kind: ActionKind
    target: str  # the outcome, flag or fact the action is about
    operand: Operand | None = None  # SET, ADD, ASSUME
    expression: Expression | None = None  # CALC
    lookup: Lookup | None = None  # LOOKUP

    @model_validator(mode="after")
    def _shape(self) -> Action:
        needs_operand = self.kind in (ActionKind.SET, ActionKind.ADD, ActionKind.ASSUME)
        if needs_operand != (self.operand is not None):
            raise ValueError(f"'{self.kind.value}' action has the wrong value fields")
        if (self.kind is ActionKind.CALC) != (self.expression is not None):
            raise ValueError(f"'{self.kind.value}' action has the wrong expression fields")
        if (self.kind is ActionKind.LOOKUP) != (self.lookup is not None):
            raise ValueError(f"'{self.kind.value}' action has the wrong lookup fields")
        return self


class Statement(_Model):
    """One numbered step of the `## Rule` section.

    kind "if":          conditions (joined by `join`) and actions
    kind "otherwise":   actions only (the default for the outcomes it sets)
    kind "always":      actions only, applied to every case (needs `match: all`)
    kind "unconfirmed": the whole step is still open; `text` holds what was written in [ ]
    """

    kind: Literal["if", "otherwise", "always", "unconfirmed"]
    join: Literal["and", "or"] = "and"
    conditions: list[Condition] = []
    actions: list[Action] = []
    text: str | None = None

    @model_validator(mode="after")
    def _shape(self) -> Statement:
        if self.kind == "unconfirmed":
            if not self.text or self.conditions or self.actions:
                raise ValueError("an unconfirmed step holds only its text")
        else:
            if self.text is not None or not self.actions:
                raise ValueError("a step needs actions and no free text")
            if (self.kind == "if") != bool(self.conditions):
                raise ValueError(
                    "'If' steps need conditions; 'Otherwise' and 'Always' steps have none"
                )
        return self


Kind = Literal["decision rule", "decision table", "data requirement", "data validation", "list"]


class RuleMetadata(_Model):
    id: str
    name: str
    kind: Kind
    owner: str
    version: int
    effective: str | None = None  # an ISO date, or `[ ... ]` while it is still to be set
    status: str | None = None
    match: Literal["first", "all"] = "first"
    source: str | None = None  # a copy of a rule another team owns (read-only)
    source_version: str | None = None
    uses: list[str] = []  # rules only (a list has none)
    produces: list[str] = []
    lists: list[str] = []  # ids of the list rules this rule reads
    columns: list[str] = []  # lists only: one name per column of the Values table

    @field_validator("version")
    @classmethod
    def _version_positive(cls, v: int) -> int:
        if v < 1:
            raise ValueError("version must be 1 or more")
        return v

    @field_validator("effective")
    @classmethod
    def _effective_shape(cls, v: str | None) -> str | None:
        if v is None:
            return v
        if v.startswith("[") and v.endswith("]") and len(v) > 2:
            return v
        try:
            date.fromisoformat(v)
        except ValueError as exc:
            raise ValueError(
                "effective must be a date like 2026-12-01, or [ ... ] if not set yet"
            ) from exc
        return v

    @model_validator(mode="after")
    def _fields_for_the_kind(self) -> RuleMetadata:
        if self.kind == "list":
            for name in ("uses", "produces", "lists"):
                if getattr(self, name):
                    raise ValueError(f"a list does not take '{name}'")
            if self.match != "first":
                raise ValueError("a list does not take 'match'")
            if not self.columns:
                raise ValueError("a list needs 'columns'")
        else:
            if self.columns:
                raise ValueError("only a list takes 'columns'")
            if not self.uses or not self.produces:
                raise ValueError("a rule needs 'uses' and 'produces'")
        if self.source_version is not None and self.source is None:
            raise ValueError("'source-version' needs 'source'")
        return self


class ExampleTable(_Model):
    """The Examples table of a rule, or the Values table of a list."""

    headers: list[str]
    rows: list[list[str]]

    @model_validator(mode="after")
    def _rectangular(self) -> ExampleTable:
        if not self.headers:
            raise ValueError("the table needs columns")
        if not self.rows:
            raise ValueError("the table needs at least one row")
        if any(len(r) != len(self.headers) for r in self.rows):
            raise ValueError("every row needs one cell per column")
        return self


class Rule(_Model):
    """A rule (steps and examples) or a list (a table of values), by `metadata.kind`."""

    metadata: RuleMetadata
    what_it_does: str
    statements: list[Statement] = []
    examples: ExampleTable | None = None
    values: ExampleTable | None = None
    notes: str = ""

    @model_validator(mode="after")
    def _parts_for_the_kind(self) -> Rule:
        if self.metadata.kind == "list":
            if self.statements or self.examples is not None:
                raise ValueError("a list has values, not steps and examples")
            if self.values is None:
                raise ValueError("a list needs a Values table")
            if len(self.values.headers) != len(self.metadata.columns):
                raise ValueError("the Values table needs one column for each name in 'columns'")
        else:
            if self.values is not None:
                raise ValueError("only a list has a Values table")
            if not self.statements or self.examples is None:
                raise ValueError("a rule needs steps and examples")
        return self
