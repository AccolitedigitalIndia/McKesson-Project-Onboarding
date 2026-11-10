# Rule file format

The rule format is defined once, in the shared package `packages/python/rule-schema`:

- grammar and examples: [`packages/python/rule-schema/GRAMMAR.md`](../../packages/python/rule-schema/GRAMMAR.md)
- parser, writer and models: `rule_schema.parse_rule`, `rule_schema.write_rule`, `rule_schema.Rule`
- sample rules in the format: `src/onboard_rules/seed/` (12 rules and 2 lists)

This service reads and writes rules only through that package, and checks them with
`onboard_rules/validators/` (syntax, completeness, conflicts, quality) against the data catalog in
`domain/catalog/`.

## What changed from the earlier plain-English format

- Each numbered step is now a fixed sentence form, for example
  `If annual_spend is above $20,000,000, then set path to Monitored.`, so a program can read it. Facts are
  written by name (`annual_spend`), not by label; example-table column headings still use the catalog labels.
- Kinds `data requirement`, `data validation` and `list` are still supported. Lists have `columns` and a
  `## Values` table; a rule reads a list with `lists:` and an `add the ... in <list> for ...` step.
- Copies of another team's rules keep `source` and `source-version`; the validators reject an edited copy.
- `pending` entries and follow-ups are no longer part of the format.
