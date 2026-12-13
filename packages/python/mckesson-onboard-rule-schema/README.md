# mckesson-onboard-rule-schema

Shared rule format (WI-5): the grammar, Pydantic models (`Rule`, `RuleMetadata`, `Condition`, `Action`) and a
deterministic parser for rule markdown. Pure Python, no I/O. Other services import it; it imports nothing from them.

- Grammar and examples: [GRAMMAR.md](GRAMMAR.md)
- Sample rules (the 11 in `Sample_Rules_Onboarding`): [tests/samples/](tests/samples/)

```python
from rule_schema import parse_rule, write_rule, RuleParseError

try:
    rule = parse_rule(text)  # -> Rule
except RuleParseError as e:
    print(e)  # "line 9: the 'owner' field is missing from the header"
    print(e.line, e.message)

rule.metadata.id, rule.statements[0].conditions[0].fact
write_rule(rule)  # canonical markdown; parse_rule(write_rule(r)) == r
```

## Use it from another service

This package follows `packages/python/mckesson-onboard-shared-api`: it is not installed, a consumer puts its `src` on the path. In the
consumer's `pyproject.toml`:

```toml
[tool.pytest.ini_options]
pythonpath = ["src", "../../packages/python/mckesson-onboard-rule-schema/src"]   # adjust the relative path
```

(For a service under `services/`, that is `../../packages/python/mckesson-onboard-rule-schema/src`.) Runtime and mypy need the same
path (`PYTHONPATH`, or `mypy_path`).

## Develop

```bash
cd packages/python/mckesson-onboard-rule-schema
poetry install
poetry run pytest
poetry run ruff check . && poetry run ruff format --check .
poetry run mypy src tests
```

## What it does not do

It reads the form of a rule. It does not check facts against the fact catalog, whether steps agree with `uses` and
`produces`, how many examples a rule has, or whether the examples match the steps. Those are validation (WI-6) and
examples-as-tests (WI-7). `Condition` and `Action` are the authoring-level structure of a step; the executable
form is decided in WI-14.
