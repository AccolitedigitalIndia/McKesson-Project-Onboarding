# Seed Fixtures

Static JSON fixtures for PoC demos. Loaded at API startup into in-memory stores.

**All regulatory identifiers in these files are synthetic.** No real DEA, NPI,
GLN, HIN, or state license values are used. Values are chosen to pass L1.3
format validation but do not refer to actual registered entities.

## Files

- `customers.json` — one customer per archetype. `cust-patel-ophthalmology` is
  the hero customer used across all demo scenarios.
- `archetypes.json` — archetype definitions (required fields/documents/risk).
- `requirements.json` — requirements catalogue. Items with `fieldRef` mirror a
  customer field; items without are action-style tasks.

## Naming conventions

`archetypes.json` `requiredFields` uses **flat snake_case** names
(`address_line_1`, `contact_first_name`). These are the vocabulary of the
L1.3 workflow runtime, which evaluates a flat intake payload, not the
nested `CustomerProfile` schema.

Requirements items' `fieldRef` uses **dotted snake_case paths** into
`CustomerProfile` (e.g. `business_info.dba`). These match Pydantic field
names (not the camelCase aliases) so `_assert_path_exists` can walk the
model via `model_fields`.

The two vocabularies are intentional and serve different layers; the B1.5
rules engine will map between them explicitly.
