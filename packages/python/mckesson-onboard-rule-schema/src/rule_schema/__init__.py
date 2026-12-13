"""Shared rule format: grammar, Pydantic models and a deterministic parser (WI-5).

    from rule_schema import parse_rule, write_rule, RuleParseError

See GRAMMAR.md for the text format.
"""

from .errors import RuleParseError
from .models import (
    Action,
    ActionKind,
    Condition,
    ExampleTable,
    Expression,
    Operand,
    Operator,
    Rule,
    RuleMetadata,
    Statement,
)
from .parser import parse_rule
from .writer import write_rule

__all__ = [
    "Action",
    "ActionKind",
    "Condition",
    "ExampleTable",
    "Expression",
    "Operand",
    "Operator",
    "Rule",
    "RuleMetadata",
    "RuleParseError",
    "Statement",
    "parse_rule",
    "write_rule",
]
