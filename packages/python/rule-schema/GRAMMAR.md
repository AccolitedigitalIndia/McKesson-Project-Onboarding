# Rule format grammar

A rule is one markdown file: a header, then four sections. The parser (`rule_schema.parse_rule`) reads it into
a `Rule` and rejects anything it cannot read with a plain-language error and a line number. The writer
(`rule_schema.write_rule`) prints a rule back in one canonical spelling.

This is grammar version 2 (`rule_schema.GRAMMAR_VERSION`; version 1 had only `decision rule` and
`decision table`, no lists, no `Always`, no date windows and no lookups). This grammar is the *authoring* format. The structured `Condition` and `Action` it produces are engine-neutral;
the executable form the decision service runs is decided in WI-14 and may be compiled from them.

## Example

```markdown
---
id: credit-enhanced-docs
name: Enhanced credit documentation
kind: decision rule
owner: Credit / Underwriting
version: 1
effective: [to be set]
uses: [est_drug_spend]
produces: [enhanced_docs_required]
---

## What It Does

Decides whether a customer needs the heavier credit documentation path.

## Rule

1. If est_drug_spend is above [$250K or $300K, to be confirmed], then set enhanced_docs_required to yes.
2. Otherwise, set enhanced_docs_required to no.

## Examples

| Example | Estimated spend | Result |
| --- | --- | --- |
| Small practice | $80K | Standard documentation |
| Mid-size practice | $400K | Enhanced documentation |

## Notes

The threshold is $250K or $300K in the source documents. Needs confirmation.
```

More examples: the 11 sample rules in [`tests/samples/`](tests/samples/).

## Header

Between two `---` lines. One `name: value` per line (a flat subset of YAML: no nesting, no multi-line values).
Field order does not matter; the writer always prints them in the order below.

| Field | Required | Value |
| --- | --- | --- |
| `id` | yes | lowercase letters, digits, single hyphens: `monitored-path` |
| `name` | yes | text |
| `kind` | yes | `decision rule`, `decision table`, `data requirement`, `data validation` or `list` |
| `owner` | yes | text |
| `version` | yes | whole number, 1 or more |
| `effective` | no | a date `2026-12-01`, or `[ ... ]` while it is still to be set |
| `status` | no | text, for example `proposed` |
| `match` | no | `first` (default) or `all`, see below |
| `source` | no | a copy of a rule another team owns (read-only), text |
| `source-version` | no | the version of that source, text (needs `source`) |
| `uses` | rules | the facts the rule reads: `[a, b]`, names in lowercase letters, digits, underscores |
| `produces` | rules | the outcomes the rule sets: `[x, y]`, same naming |
| `lists` | no | the ids of the lists the rule reads: `[state-address-groups]` (lowercase letters, digits, hyphens) |
| `columns` | lists | the names of the list's columns: `[license_state, address_group]` |

Unknown fields, repeated fields and empty values are errors.

## Sections

Exactly these four, each once, in this order, each starting with `## `:

1. `## What It Does`: plain text. Must not be empty.
2. `## Rule`: numbered steps, one per line, numbered `1.`, `2.`, `3.` in order.
3. `## Examples`: one markdown table: a row of column names, a `| --- | --- |` line, then at least one row,
   every row with one cell per column. No blank lines inside the table.
4. `## Notes`: free text. May be empty. Put the source, open questions and anything a step cannot say here.

### Lists

A rule with `kind: list` is a table of values other rules look up (for example each state and its address group).
It has `columns` instead of `uses` and `produces`, takes no `lists` or `match`, and its sections are
`## What It Does`, `## Values` (a table with one column for each name in `columns`, at least one row) and
`## Notes`. A rule reads a list through `lists: [list-id]` in its header and an `add the ... in <list-id> for ...`
step.

### Copies of another team's rules

A rule with `source` (and optionally `source-version`) is a read-only copy of a rule another team owns. The
parser reads it like any other rule; the validators reject an edited copy.

## Steps

Each step is one of these forms, ending with a full stop:

| Form | Meaning |
| --- | --- |
| `If <condition>, then <action>.` | the step applies when the condition holds |
| `If <c1> and <c2>, then <action>.` | all conditions hold (or `or`: any holds; do not mix `and` with `or`) |
| `If <condition>, then <a1> and <a2>.` | several actions |
| `Otherwise, <action>.` | the default for the outcomes the step sets |
| `Always, <action>.` | applies to every case; only with `match: all` |
| `[text]` | a step that is still open. The whole step is in square brackets. |

**Condition**: `<fact> <operator> <value>`. Facts are lowercase names with underscores (`est_drug_spend`).

| Operator | Takes | Example |
| --- | --- | --- |
| `is`, `is not` | one value | `account_hierarchy is child` |
| `is above`, `is at least`, `is below`, `is at most` | one value | `location_count is above 3` |
| `is one of` | a list in `[ ]` | `state is one of [TX, CA, AZ]` |
| `includes` | one value (for multi-valued facts) | `designations includes MID` |
| `is not stated`, `is empty`, `is not empty` | nothing | `existing_customer is not stated` |
| `is within <n> days, months or years before <fact>` | a length of time and another fact | `exemption_date is within 1 year before evaluation_date` |

**Action**:

| Action | Meaning |
| --- | --- |
| `set <outcome> to <value>` | set an outcome |
| `set <outcome> to <a> plus <b>` / `minus <b>` | date plus a duration, or a list minus a list. One `plus` or `minus` per step. |
| `add <value> to <outcome>` | add to a list outcome (used with `match: all`) |
| `flag <name>` | raise a flag |
| `assume <fact> is <value>` | use a default when a fact is missing |
| `raise <outcome> one level` | move an ordered outcome up one level |
| `add the <column> in <list-id> for <fact> to <outcome>` | add the values a list gives for the fact (a list rule must have that column) |

**Values.** A value is plain text (`$300,000`, `yes`, `monitored path`) with these exceptions:

- In square brackets, `[T1]` or `[$250K or $300K, to be confirmed]`, a value is **unconfirmed**: the business has not
  settled it. The parser keeps it, marks it `unconfirmed`, and does not reject it.
- A value that contains ` and `, ` or ` or `, then` goes in double quotes: `"Bank and credit"`. Inside the list of
  `is one of`, a value with a comma goes in quotes too.
- Brackets and quotes must wrap the whole value and cannot be nested.

## How the steps are meant to be read

- `match: first` (default). For each outcome, the first step that applies sets it. `Otherwise` is the default for
  the outcomes it sets, so it must be the last step for each of them, and only one per outcome.
- `match: all`. Every step that applies counts (used to collect a list, like forms in a packet). `Always` steps
  apply to every case and are only allowed here.
- `assume` steps are applied before the other steps are checked.
- A step may use an outcome set by an earlier step.

The parser checks only the form. These belong to validation (WI-6) and examples-as-tests (WI-7), not here:
whether facts and outcomes exist in the fact catalog, whether the steps agree with `uses` and `produces`,
how many examples a rule needs, and whether the examples give the results the steps would.

## Errors

Every error is plain language. It names the line when the problem is on a line, for example:

| Problem | Message |
| --- | --- |
| no `owner` in the header | `line 9: the 'owner' field is missing from the header` |
| `kind: policy` | `line 4: kind must be one of: decision rule, decision table (but it is 'policy')` |
| step without a number | `line 18: each step must be numbered and on one line, like '1. If ..., then ...'` |
| `health_system equals yes` | `line 18: I cannot read this condition: ...` |
| a row with too few cells | `line 27: this example row has 2 cells but the table has 4 columns` |
| no `## Rule` section | `the 'Rule' section is missing` |

The parser stops at the first problem. `RuleParseError.line` is the 1-based line, or `None` for a problem about the
whole file.

## The 11 sample rules

All 11 parse. Where a sample rule needs something the step grammar cannot say, the step stays open in `[ ]` or the
point is recorded in Notes.

| # | Rule | Written with |
| --- | --- | --- |
| 1 | `intake-account-structure` | `is`, `is above`, two outcomes each with first-match and one `Otherwise` |
| 2 | `intake-existing-customer` | `is not stated`, `assume`, `flag` |
| 3 | `account-sequencing` | `is`, `is not` |
| 4 | `packet-form-set` | `decision table`, `match: all`, `add`, `includes`, open `[ ]` step and unconfirmed forms |
| 5 | `credit-submission-complete` | list `minus`, `is empty`, `is not empty`, `flag`; the required list is unconfirmed |
| 6 | `credit-enhanced-docs` | unconfirmed threshold, `effective: [to be set]` |
| 7 | `shell-account-eligible` | open `[ ]` step for the undocumented conditions |
| 8 | `mdm-routing` | `decision table`, unconfirmed thresholds `[T1]`-`[T4]` |
| 9 | `sla-due-date` | date `plus` a duration; the clock pause is in Notes, not in a step |
| 10 | `document-confidence-routing` | unconfirmed threshold; the day-one "everything to a person" rule is the fact `auto_apply_enabled` |
| 11 | `queue-priority` | `decision table`, `status: proposed`, `raise ... one level` |

Rules 5, 7 and 10 use a fact that is not in the source's own list (`missing_documents` as a working outcome,
`parent_account_number`, `auto_apply_enabled`). Each is explained in that rule's Notes.
