# Rule file format

Every rule and list is one markdown file: a short header, then sections. Business users never see the
file; the agent writes it and the server generates Word documents from it. The checks read it now and
the generation prototype will read it later. `rules_editor/format.py` is the reference implementation:
parsing a file and writing it back gives the same text.

## Example

```markdown
---
id: monitored-path
name: Monitored path for large accounts
kind: decision rule
owner: Sales Ops
version: 3
effective: 2026-12-01
uses: [health_system, annual_spend]
produces: [path]
---

## What It Does

Decides whether a case follows the monitored path or the automated path.

## Rule

1. If the customer is a health system, use the monitored path.
2. If annual spend is more than $20,000,000, use the monitored path.
3. Otherwise, use the automated path.

## Examples

| Example             | Health system | Annual spend | Path      |
| ------------------- | ------------- | ------------ | --------- |
| Small clinic        | No            | $2,000,000   | Automated |
| Exactly on the line | No            | $20,000,000  | Automated |
| Just over the line  | No            | $20,000,001  | Monitored |

## Notes

Free text: where the rule came from, open questions, placeholders ("Sample data: ...").
```

## Header

| Field | Meaning |
| --- | --- |
| `id`, `name`, `owner` | Identity. `id` is the file's key. |
| `kind` | `decision rule`, `data requirement`, `data validation` or `list`. |
| `version`, `effective` | Owned by the rule store, not the author. A draft keeps the values of the version it started from (empty for a new rule). Approval rewrites them. |
| `uses` | Catalog fact names, or another rule's outcome name (that is how rules depend on each other). |
| `produces` | Catalog outcome names. |
| `lists` | Ids of lists the rule reads. Statements refer to a list by its name. |
| `columns` | Lists only, instead of `uses` / `produces`. Each is a catalog fact or outcome. |
| `source`, `source-version` | A copy of a rule another team owns. Copies are read-only. |
| `pending` | Entries the catalog does not have yet (see below). |

## Sections

* **What It Does**: plain-English purpose.
* **Rule**: numbered plain-English statements. In decision rules and data validations the first
  statement that applies wins. In data requirements every statement that applies counts: a
  list-of-choices outcome collects the values from all of them, and a yes/no outcome is yes if any
  statement that applies sets it to yes.
* **Examples**: a table, at least three rows. These are the regression tests: a runner should evaluate
  every row of every rule and compare the outcome columns.
* **Notes**: free text.
* A list has **Values** (a table) instead of Rule and Examples.

A statement *mentions* a fact when it contains the fact's catalog label or one of its aliases,
ignoring case. The checks use this to warn about header facts no statement mentions.

## Examples table

* The first column names the example. The other headings are catalog **labels**, facts first, then
  outcomes. A heading may also be a pending fact, matched ignoring case.
* Values are converted by the fact's type: `yes/no` (Yes/No), `number`, `money` (`$20,000,000`),
  `date` (`2026-12-01`), `choice` and `state` (one allowed value), `choices` (allowed values separated
  by commas, `W-9, Bank statement`), `text`. An empty cell means the example leaves the fact unset.
* Input columns are the facts in `uses` (including another rule's outcome); output columns are the
  outcomes in `produces`.
* Examples that evaluate on a date need an `Evaluation date` column.

## Pending entries

A rule that needs something the catalog lacks lists it, with the id of the follow-up that asks for it:

```yaml
pending:
  - fact: years in business
    follow-up: FU-12
  - value: New vendor form
    outcome: required_documents
    follow-up: FU-13
```

Statements and examples may use a pending fact or value by name; it is kept as text and not
type-checked. A rule with pending entries is **blocked**: it can be approved but must not go live until
a developer adds the entry, the follow-up is closed, and a later change replaces the pending entry with
the catalog entry.

## Data catalog

`catalog/facts.yaml` and `catalog/outcomes.yaml` (developers maintain them; the agent can only read
them). Each entry has `name`, `label`, `aliases`, `type`, `values` (for choices), and for facts a
`description`, `collected` (does OnBoard collect it at intake) and `downstream` systems.

## Checks

Errors block submit and approval: file does not parse; unknown fact, outcome or list; value invalid
for its fact; fewer than three examples; same inputs with different outcomes; pending entry naming a
missing follow-up or an entry already in the catalog; edited copy. Warnings are shown only: fact not
collected at intake; example does not set a used fact; header fact not mentioned; blocked rule; closed
follow-up on a pending entry.
