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


# Operators that take no value / a list of values; every other operator takes exactly one.
NO_OPERAND_OPERATORS = frozenset({Operator.NOT_STATED, Operator.EMPTY, Operator.NOT_EMPTY})


class Condition(_Model):
    """`<fact> <operator> <value>`, for example `est_drug_spend is above $300,000`."""

    fact: str
    operator: Operator
    operands: list[Operand] = []

    @model_validator(mode="after")
    def _operand_count(self) -> Condition:
        n = len(self.operands)
        if self.operator in NO_OPERAND_OPERATORS and n != 0:
            raise ValueError(f"'{self.operator.value}' takes no value")
        if self.operator is Operator.ONE_OF and n < 1:
            raise ValueError("'is one of' needs at least one value")
        if (
            self.operator not in NO_OPERAND_OPERATORS
            and self.operator is not Operator.ONE_OF
            and n != 1
        ):
            raise ValueError(f"'{self.operator.value}' takes exactly one value")
        return self


class ActionKind(StrEnum):
    SET = "set"  # set <outcome> to <value>
    CALC = "calc"  # set <outcome> to <left> plus|minus <right>
    ADD = "add"  # add <value> to <outcome>
    FLAG = "flag"  # flag <name>
    ASSUME = "assume"  # assume <fact> is <value>
    RAISE = "raise"  # raise <outcome> one level


class Expression(_Model):
    """`<left> plus <right>` or `<left> minus <right>` (dates plus a duration, list minus list)."""

    left: Operand
    op: Literal["plus", "minus"]
    right: Operand


class Action(_Model):
    kind: ActionKind
    target: str  # the outcome, flag or fact the action is about
    operand: Operand | None = None  # SET, ADD, ASSUME
    expression: Expression | None = None  # CALC

    @model_validator(mode="after")
    def _shape(self) -> Action:
        needs_operand = self.kind in (ActionKind.SET, ActionKind.ADD, ActionKind.ASSUME)
        if needs_operand != (self.operand is not None):
            raise ValueError(f"'{self.kind.value}' action has the wrong value fields")
        if (self.kind is ActionKind.CALC) != (self.expression is not None):
            raise ValueError(f"'{self.kind.value}' action has the wrong expression fields")
        return self


class Statement(_Model):
    """One numbered step of the `## Rule` section.

    kind "if":          conditions (joined by `join`) and actions
    kind "otherwise":   actions only (the default for the outcomes it sets)
    kind "unconfirmed": the whole step is still open; `text` holds what was written in [ ]
    """

    kind: Literal["if", "otherwise", "unconfirmed"]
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
                raise ValueError("'If' steps need conditions; 'Otherwise' steps have none")
        return self


Kind = Literal["decision rule", "decision table"]


class RuleMetadata(_Model):
    id: str
    name: str
    kind: Kind
    owner: str
    version: int
    effective: str | None = None  # an ISO date, or `[ ... ]` while it is still to be set
    status: str | None = None
    match: Literal["first", "all"] = "first"
    uses: list[str]
    produces: list[str]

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


class ExampleTable(_Model):
    headers: list[str]
    rows: list[list[str]]

    @model_validator(mode="after")
    def _rectangular(self) -> ExampleTable:
        if not self.headers:
            raise ValueError("the examples table needs columns")
        if not self.rows:
            raise ValueError("the examples table needs at least one row")
        if any(len(r) != len(self.headers) for r in self.rows):
            raise ValueError("every example row needs one cell per column")
        return self


class Rule(_Model):
    metadata: RuleMetadata
    what_it_does: str
    statements: list[Statement]
    examples: ExampleTable
    notes: str = ""
