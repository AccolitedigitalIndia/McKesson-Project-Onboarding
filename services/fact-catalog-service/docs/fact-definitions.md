# Fact definitions: source of truth and ownership

**Decision record for MPL-231 (WI-11).** Status: proposed, to be acknowledged by the Tech Lead
and Product Owner.

## Decision
1. **Source of truth:** `src/app/data/facts.yaml` in this repository.
2. **Maintainer:** backend developers, through pull requests (the setup document calls the
   catalog "developer-maintained"). The Product Owner reviews the business meaning of new
   categories and allowed values in the same pull request.
3. **Loading:** `python -m app.seed` (image) or `scripts/seed_facts.py` (local) loads the YAML into PostgreSQL. It is a release step (the
   compose `seed` service, or `docker run <image> python -m app.seed`), run after migrations.
4. **Admin additions:** `POST /facts` adds an entry with `source = 'admin'`.

## Loader rules
| Situation | Behaviour |
| --- | --- |
| Invalid YAML (bad type, choice without values, duplicate name or label, an alias that is another entry's label or alias, unknown related fact) | Exit 1 listing every problem. The database is not touched. |
| Run twice | Second run changes nothing (no writes, `updated_at` does not move). |
| Entry changed in the YAML | The seed row is updated; only that row's `updated_at` moves. |
| Seed fact removed from the YAML | Reported as an orphan and **kept** (rules may still reference it). Delete it deliberately if it is really gone. |
| YAML defines a name that exists with `source = 'admin'` | Stops with an error; nothing is changed. The loader never overwrites admin facts. |
| YAML defines a label (ignoring case) that an admin fact or an orphaned seed fact already has | Stops with an error; nothing is changed. Labels are how example-table columns are matched to facts, so they must be unique. |
| Two seed facts swap labels in one run | Refused by the database (the unique label index is checked per statement); the load rolls back. Do it in two steps. |
| Admin fact exists, YAML never mentions it | Left alone. |
| Two loader runs at once | Serialized by a Postgres advisory lock. |

## Why YAML in the repo
- Fact definitions are reviewed, versioned and diffed like code, and shipped in the image.
- The rule editor and the decision service need a stable contract; a pull request is the
  natural place to agree a new fact before a rule uses it.
- `tests/unit/test_facts_yaml.py` keeps the catalog in step with the sample rules.

## Entry shape and types
An entry has `name`, `label`, `aliases`, `kind`, `type`, `category`, `description`, `example`,
`allowed_values`, `collected_at_intake` and `downstream_systems`. The shape and the type
vocabulary (`yes/no`, `number`, `money`, `text`, `date`, `choice`, `choices`, `state`) are the
rule editor's own (`services/onboard-rules/FORMAT.md`), so the editor's validators, the MCP tool
`get_fact_catalog` (via `GET /catalog`) and this service agree without a mapping layer. Lists
(documents, forms) and durations have no matching type and are stored as `text`.

## Read-only contract
The rule editor (`onboard-rules`, `onboard-mcp`) and the decision service only call `GET`
endpoints. The service has no PUT, PATCH or DELETE routes.

## Known gap
The service has no authentication, so "only an admin can add facts" is **not enforced inside
this service**. It must be enforced by the BFF / MCP in front of it, and the service must not
be exposed beyond that private network. Cheapest follow-up: an `ADMIN_TOKEN` check on
`POST /facts`.

## Open items for the Product Owner
- Confirm the categories: `account`, `customer`, `credit`, `packet`, `routing`, `sla`,
  `document`, `case`.
- Confirm incomplete value lists marked in the YAML descriptions: `gpo_type`, `customer_group`,
  `underwriting_status`.
- Confirm the relationship types (`derived_from`, `related_to`), chosen here because the
  setup document does not define any.
- Confirm the labels and aliases, and the `collected_at_intake` flags: they are a first guess
  (only what the customer supplies is `true`). `downstream_systems` is empty because no
  document names the systems.
- The editor's own catalog (`onboard-rules/.../catalog/*.yaml`) still holds the older POC demo
  set (`archetype`, `annual_spend`, `path`, ...). Switching the editor to this service needs
  an agreed set of entries; that migration is outside MPL-231.
