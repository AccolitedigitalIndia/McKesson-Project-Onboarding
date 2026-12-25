---
name: start-wfc
description: Start every service the Workflow Test Console (WFC) needs on this machine (Temporal, user-service, case-service, configurator-service, workflow runner, bff-internal with mock sign-in, web-internal) and print the sign-in and console URLs. Use when the user says "start WFC", "bring all services up", or wants to test the Workflow Test Console locally. Pair with reset-local-db, which creates the sign-in users.
tags:
  - local-dev
  - workflow
---

# Start the Workflow Test Console locally

```bash
python .claude/skills/start-wfc/start_wfc.py                          # start, profile local
python .claude/skills/start-wfc/start_wfc.py --profile local_mock     # start with the mock sign-in and mock cases
python .claude/skills/start-wfc/start_wfc.py --stop                   # stop what it started
```

## Profiles

| | `local` (default) | `local_mock` |
|---|---|---|
| Meant to be | the same as dev and QA | a quick run with nothing real |
| Sign-in | email + password at `/login/ba` (`PASSWORD_LOGIN=true`) | mock staff sign-in: `http://localhost:5174/auth/login?login_hint=admin@mckesson.example` (`SIGNIN_GATEWAY=mock`) |
| Sessions | database (`SESSION_BACKEND=db`) | in memory |
| Dashboard cases | the database (`CASE_SOURCE=db`, as in dev) | mock cases (`CASE_SOURCE=mock`) |
| Needs | `reset-local-db` first (creates the sign-in users and permissions) | `reset-local-db` too (role `portal.admin`, McKesson tenant); the script then gives the mock administrator a database row (`seed_wfc_admin.py`), before anything starts, and stops if they are missing |

Both run with `ENVIRONMENT=local` (the developer-only switches of the services). The profile only decides the bff-internal settings above; a service that is already running is left alone, so to change profile stop bff-internal first (or `--stop`) and start again.

It starts, in order, each only if its port is free (a port already in use is reported and left alone, never killed):

| Service | Port | Notes |
|---|---|---|
| Temporal dev server | 7233 | `temporal server start-dev --headless` (CLI: `winget install Temporal.TemporalCLI`); without it nothing is evaluated or sent |
| user-service | 8003 | `ENVIRONMENT=local`, one key per caller |
| case-service | 8006 | `ENVIRONMENT=local`, one key for the runner (`CASE_SERVICE_TOKENS`); without it the runner's start event is refused (503) |
| configurator-service | 8010 | `CONFIGURATOR_ALLOW_DEV_ACTOR=true` |
| workflow runner (WFR) | 8004 | `services/mckesson-onboard-workflow-runner/scripts/dev-start.ps1` (console API on, Temporal engine) |
| bff-internal | 8001 | `PASSWORD_LOGIN=true`, `SESSION_BACKEND=db`, `WF_RUNNER_UI=true`; its `.env` is not edited, the process environment overrides it |
| web-internal | 5174 | Vite |

Before the first start it refuses a database host that is not this machine (only the host is printed), and for `local_mock` seeds the mock administrator (see Rules). Profile `local` sets `SIGNIN_GATEWAY` empty so a `mock` left in the bff-internal `.env` cannot win.

`--stop` ends a recorded process only if it is still alive and its port still listens; otherwise it leaves it alone and drops the entry.

Then sign in at `http://localhost:5174/login/ba` (email + password, the same sign-in as dev and QA) and open `http://localhost:5174/internal/admin/console`.

## Rules

- The database URL is read from `DATABASE_URL`, else from `apps/mckesson-onboard-bff-internal/.env`, and goes to the children through their environment only. Never print it or write it to a file. The service keys in the script are local development keys, not secrets.
- Logs: `logs/wfc-<service>.log` (runner: `logs/worker-dev.log`), git-ignored. The process ids it started are in `logs/wfc-pids.json`; `--stop` ends only those.
- Stop only what you started. Do not run it twice at once.
- For a clean database run the `reset-local-db` skill first (and stop the services before it).
- `local`: the dev/QA password sign-in (ADR-0009), allowed locally with `ENVIRONMENT=local`. The users come from the `PWLOGIN_*` migrations that `reset-local-db` runs: `sree_admin@mck.com` chooses a password the first time (date of birth and two security answers, on `/login/ba`), and the `mckesson_<team>_<role>@mck.com` test users (including `mckesson_admin@mck.com`, `portal.admin`) have the shared dev/QA test password. The console needs `roles.manage` or `wf_runner.access`; `portal.admin` has it.
- `local_mock`: the mock people live in bff-internal's memory, but the runner and the configurator ask user-service (the database) what a person may do, so the script seeds the mock `admin@mckesson.example` (active internal user, `portal.admin`, `roles.manage` and `configurator.access` mapped; local host only). Only that user can open the console; the other mock users sign in but get 403 there.
- If the runner dies with `ModuleNotFoundError` (for example `integration_core`), its virtualenv is stale: `poetry install` in `services/mckesson-onboard-workflow-runner`, then run the skill again.
- The workflow the console runs is the **draft** that `reset-local-db` published from `services/mckesson-onboard-workflow-runner/itests/db/v2/` on the checked-out branch (a laptop does not apply the frozen `WFR_*` releases). To test flow v2.4 (database version 7), check out the branch that holds it (the PR #193 branch, `feat/workflow-v2-4/release-v7`) before `reset-local-db`, and stop the services first. Signing follows the tab: each signed document is a DocuSign webhook (play `docusign.signature.checked`, status `passed`), with a manual override (`portal.document.uploaded`) that a mock signature check validates.
- Lookups, document scan and check, invitations and most rules are simulated by the runner locally; say so, never present a mock result as real.
