## Summary
<!-- 2-4 sentences: what changes and why. Lead with the outcome. The title carries the ticket: [MPL-123] scope: summary -->

## Intent
<!-- What problem does this solve, and what is the acceptance criteria? Paste the ticket's text if the reviewer cannot open it.
     What must NOT change? What did you decide not to do, and why? -->

## Related
- Ticket(s):
- ADR(s) / docs relied on or changed:

## Changes
<!-- Grouped by area (apps/, services/, packages/, db, infra/, docs/). One bullet per meaningful change. -->

## Risk areas (where a reviewer should look hardest)
<!-- Tick what applies and say where. -->
- [ ] Tenant scope or who-sees-what (`tenant_scope`, `visibility.py`): 
- [ ] Permissions or roles (route declarations, permission mappings, migrations that map codes to roles): 
- [ ] UI to backend contract (Zod / Pydantic / API paths / BFF status mapping): 
- [ ] Database migration (revision id, `down_revision`, data already in the table): 
- [ ] Workflow / Temporal (workflow code, release revision, events, timers): 
- [ ] Deploy / configuration (env vars, secrets, Helm values for dev AND QA, connection pools): 
- [ ] Security or personal data (logs, errors, secrets, input handling): 

## Security & tenancy
- **Authorization (ADR-0007)**: <every new/changed route declares its permission; permission read from the database, not the token>
- **Tenant isolation (ADR-0008)**: <how access is scoped; a foreign id is answered like a missing one>
- **Data handling**: <nothing secret or personal in logs, events, errors, commits>

## Observability (ADR-0005)
<!-- New or changed log events, outbound-call timing, error envelope use - or "No backend changes". -->

## Database / migrations
<!-- Revision ids and their down_revision, upgrade/downgrade safety, backfill, ordering with other branches - or "None". -->

## Deploy notes
<!-- Anything to do before or after the merge (a vault secret, a Terraform apply, a Temporal search attribute), and whether
     the previous release's code still works against this migration. Or "None". -->

## How to verify
<!-- What you ran and saw (tests, a request, a screenshot or recording for a UI change). Do not tick a box you did not run. -->
- [ ] `pnpm verify` or the relevant package gates (`pnpm lint:python`, `pnpm test`, `pnpm test:int`, `pnpm db:test`)
- [ ] Context documents regenerated if routes, UI routes or Helm values changed (`python .claude/skills/sree_reviews/scripts/gen_context.py code`)
- Manual check:

## Reviewer notes
<!-- Known gaps, follow-ups, decisions that need sign-off. -->
