---
name: reset-local-db
description: Drop the local development database (mckesson_dev), recreate it, run the Alembic migrations to head and seed and publish the workflow. Use when the user says "reset local db", "reset the DB", "drop mckesson_dev", or before testing the Workflow Test Console from a clean state.
tags:
  - database
  - local-dev
---

# Reset the local database

Wipes the **local** development database and rebuilds it: terminate connections, `DROP DATABASE`, `CREATE DATABASE`,
`alembic upgrade head`, then `scripts/dev_db.py seed` (the workflow is loaded and published). Every onboarding, task and
user in it is lost.

## Rules

- **Local only.** The script refuses a host that is not this machine and any database not named exactly `mckasson_dev`. A port-forward to the shared dev database (`kubectl port-forward`, a tunnel) ALSO appears as `localhost:5432/mckasson_dev`, so close every forward first; `--confirm-name <name>` (repeating the exact name) is the only way to reset another name.
- **The password stays out of everything.** The URL is read from `DATABASE_URL`, else from the `DATABASE_URL` line of
  `apps/mckesson-onboard-bff-internal/.env`, inside the script. Never print it, write it to a file or put it in an answer
  (host, port and database name only). If neither exists, ask the user to set `DATABASE_URL` in the shell.
- The user asked for the reset by invoking this skill, so no second confirmation is needed. Never point it at a shared database.
- Stop only the processes you started. A running runner or service holds connections: the script terminates them, but tell
  the user to stop the worker first (`services/mckesson-onboard-workflow-runner/scripts/dev-stop.ps1`) and restart it afterwards.

## Run

```bash
cd services/mckesson-onboard-workflow-runner
poetry run python ../../.claude/skills/reset-local-db/reset_local_db.py --yes
```

It prints `done: <host>:<port>/<db> is at head with the workflow seeded and published`. A failure in `alembic` or the
seed stops it with the error; the database is then dropped and empty or half built: fix the cause and run it again.

## What the local database has

The script runs the migrations with `ENVIRONMENT=local`, which counts like dev and QA for the developer-database migrations (ADR-0009):
the password sign-in table and users (`PWLOGIN_0001` to `0004`: `sree_admin@mck.com` and one `mckesson_<team>_<role>@mck.com` per staff role, with
`portal.admin` mapped to its permissions), the Provider Solutions and SES test leads and specialists (`ASSIGN_0001`: `ps_onb_tl`, `ps_onb_spec`, `ses_onb_tl`, `ses_onb_spec`) and the console role `system.wf_runner` (`WFRUNNER_0001`). Sign in at `/login/ba`.

The last step gives each role that holds no permission its permissions from the *proposed* matrix (`mckesson_db.permission_matrix`, pending sign-off): without it the
onboarding team lead and specialist (and any role with no mapping) get no session (the sign-in is refused with a reference). `VIS_0001` maps `case.view_all_in_tenant` to
`onboarding.team_lead` and `portal.admin` where the role already holds a permission. Roles that already hold a mapping are
left alone. `reset_local_db.py --matrix-only` applies just this step to the existing database.

Still skipped locally: the workflow release revisions (`APPLY_WORKFLOW_RELEASES` is not true: the workflow comes from the seed instead) and the case-view
templates (`case_views_seed_skipped`: department users get 404 `no_case_view`). To get them, run the migration once with `APPLY_WORKFLOW_RELEASES=true`
(the release needs an active `portal.admin`, which the users above provide).

## After the reset

Start user-service (8003), configurator-service (8010), the runner (`dev-start.ps1`, 8004), bff-internal (8001) and web-internal (5174);
the Workflow Test Console is at `/internal/admin/console`.
