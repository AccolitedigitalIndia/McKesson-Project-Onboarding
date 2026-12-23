# mckesson-onboard-configurator-service

Internal service (port **8010**) that owns the `config` schema: the workflow definition (workflows,
versions, steps, actions, facts, milestones), the event catalogue, parameters, the data dictionary,
adapters, notification templates, SLA milestones and reason codes. Never exposed to a browser.

It serves two callers, each with its own key (`X-Service-Token`):

| Caller | Routes | Purpose |
| ------ | ------ | ------- |
| `bff-internal` | `/configurator/...` | The Configurator: draft, edit, validate, approve, publish a workflow version (staff screens). Needs `configurator.access`, asked of the user-service on every call (`X-Actor-Uid` names the person). |
| `workflow-runner` | the read API below | What the runner reads at run time, so that it needs no access to `config`. |

Rules (`config.rule`, `config.rule_version`) are **not** here: they stay in `mckesson-onboard-rules`.
Migrations are not here either: they stay in `packages/python/mckesson-onboard-db` (this service
runs none). The service reads no `runtime` or `onboard` table: who may configure comes from
user-service `GET /users/{uid}/access`.

## Read API (caller `workflow-runner`)

Every answer has an `ETag` and a `Cache-Control`; `If-None-Match` gets a 304. Batches take at most
200 ids or keys (422 above that).

| Route | Cache |
| ----- | ----- |
| `GET /workflow-versions?uids=`, `/workflow-versions/{uid}` | 60 s when every version in the answer is published, else 0 (revalidate: the status changes on approve and publish) |
| `GET /workflow-versions/{uid}/steps`, `/workflow-versions/{uid}/milestones`, `/workflow-steps?uids=` | 60 s |
| `GET /workflow-versions/{uid}/snapshot` (the pinned definition, its sha256, whether it still matches) | published: immutable, kept for good by uid; draft: not kept |
| `GET /customer-types?keys=&uids=` | 60 s |
| `GET /customer-types/{uid}/current-workflow-version?for_child=` | not kept (a publish moves it) |
| `GET /event-definitions?event_types=&uids=`, `/event-definitions/{event_type}` (with prerequisite actions), `/restart-rules` | 60 s |
| `GET /parameters/{key}?workflow_version_uid=` (the version's scope first, then the foundation) | 60 s |
| `GET /data-fields`, `/document-types`, `/reason-codes`, `/sla-milestones`, `/adapter-operations`, `/notification-templates`, `/notification-audiences` | 60 s |
| `GET /health`, `GET /ready` | public |

`API_INVENTORY.md` maps each `config` access of the workflow runner to its route here.

## Portal settings (caller `bff-internal`)

The intake wizard and the upload rules an administrator changes with no release (MK2-03-02).

| Route | |
| ----- | - |
| `GET /configurator/settings/intake/{customer_type}` | the published intake pages |
| `PUT /configurator/settings/intake/{customer_type}` | publish a new set of pages (the set before is retired) |
| `GET /configurator/settings/document-types` | the published rule of each document type |
| `GET /configurator/settings/document-types/{type}` | every version of one type's rule, newest first |
| `PUT /configurator/settings/document-types/{type}/rule` | save a draft: `max_file_bytes`, `allowed_content_types` |
| `POST /configurator/settings/document-types/{type}/rule/{n}/publish` | publish draft `n` |

A rule draft is published by a person who made no change in it: anyone who saved the draft, in any
order, gets a 409 `same_approver`, and a call that names no person is refused (400 `actor_required`; 403
`person_required` where dev actors are allowed). The
three routes that change something are `@audited` (ADR-0012).

**A new document type has no rule.** Migration `MK203_0001` gave a rule (10 MB; PDF, DOC, DOCX, PNG, JPEG) only
to the types that existed when it ran. A type added later, by a release or by hand, refuses every
upload (503) until one person saves a rule (`PUT .../rule`) and another publishes it. Do both as part of the
release that adds the type. In a new environment the release loads its types after the migration, so
this applies to all of them.

## Environment

| Variable | |
| -------- | - |
| `DATABASE_URL` | required; the role needs `config`, and `audit` for the portal settings routes (they write `audit.audit_log`) |
| `CONFIGURATOR_SERVICE_TOKENS` | required; JSON `{"bff-internal": "<key>", "workflow-runner": "<key>"}`, each key at least 24 characters |
| `USER_SERVICE_URL`, `USER_SERVICE_TOKEN` | required; this service's key in the user-service's `USER_SERVICE_TOKENS` (caller `configurator-service`) |
| `USER_SERVICE_TIMEOUT_SECONDS` | default 5 |
| `CONFIGURATOR_ALLOW_DEV_ACTOR` | `true` only with `ENVIRONMENT=local` (the service refuses to start otherwise: `dev` is a deployed environment, and QA too): a read or an edit with no person is made by the system user. Approve and publish always need a person (403 `person_required`). Leave it unset anywhere the BFF is in front: it always sends the signed-in person |
| `CONFIGURATOR_ENABLE_DOCS` | `/docs`, `/redoc`, `/openapi.json` (off by default) |
| `DB_POOL_SIZE` | default 5 |

## Run

```bash
poetry install
poetry run uvicorn --factory app.main:create_app --app-dir src --port 8010
```

## Tests

`tests/` are unit tests (no database). `itests/` need a throwaway database whose name contains
`test`: `CONFIGURATOR_TEST_DATABASE_URL` (or `TEST_DATABASE_URL`). They migrate it to head and take
the `config` and `runtime` schemas off and on again, so nothing else may use it. The seed scripts
are the workflow runner's `itests/db` (one copy for both services' tests).

```bash
pnpm test        # unit
pnpm test:int    # integration
```

## Who may do what

One permission, `configurator.access`, covers read, edit, approve and publish. That is the current
product rule; do not add finer permission codes without a product decision. What keeps one person
from doing it all is not a permission, it is the two-person rule: the database refuses an approval by
the author of the draft (409 `approver_is_author`), and the route refuses an approval by anyone who
changed anything in the draft (409 `approver_is_editor`: a step, dependency, action, fact,
milestone or SLA rule, found in the audit columns and the change log), so a second person who made
no change must approve. The acting person comes from `X-Actor-Uid` (the staff BFF always sends the
signed-in person's id and never forwards the browser's); a call with no person is the system user,
which exists only with `ENVIRONMENT=local`, may read and edit, and is refused on approve and
publish.

Making a draft locks the workflow's row for at most 5 seconds: a call that cannot get the lock in
time is a 409 `draft_busy` (try again), and a call that finds an open draft lets go of the lock
at once. If the open version is already `in_review` or `approved` it cannot be edited and no new
draft can be made until it is published: the draft route answers 409 `draft_in_review` (the message
names the version), never a version id that every edit would refuse.

A step patch takes only the shapes the snapshot reads: `documents` is a list of `{"type": key}` or
`{"from_rule": key}` (one of the two), `who` a list of lowercase audience words.

Known limitations (decided, not forgotten):
- An SLA rule's task `role` is free text checked for its shape only. This service reads no `onboard`
  table (that belongs to the user-service), so a typo'd or unheld role is found at runtime, not when
  the rule is saved. A later check would go through the user-service, not a cross-schema read.
- `PUT .../sla-rules/{name}` writes the rule's event definitions into `config.event_definition`
  while the draft is edited. That table is shared by every version: the rows stay if the draft is
  never published, and an event type another version already uses gets its description overwritten.
  The row names and describes an event; it carries no behaviour.

An edit (steps, dependencies, actions, facts, milestones, SLA rules) takes its version's row FOR SHARE
and an approval or a publish takes it FOR UPDATE, so they never overlap: an approval sees every
committed edit when it checks the two-person rule, and an edit that arrives after an approval is a
409 `not_a_draft`. They wait at most 5 seconds for each other (409 `draft_busy`). `approve` and
`publish` also refuse (409 `not_a_draft` / `not_approved`) if their UPDATE moved no row.
