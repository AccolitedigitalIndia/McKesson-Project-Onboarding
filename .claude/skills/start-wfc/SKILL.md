---
name: start-wfc
description: Start every service the Workflow Test Console (WFC) needs on this machine (Temporal, user-service, configurator-service, workflow runner, bff-internal with mock sign-in, web-internal) and print the sign-in and console URLs. Use when the user says "start WFC", "bring all services up", or wants to test the Workflow Test Console locally. Pair with reset-local-db, which creates the sign-in users.
tags:
  - local-dev
  - workflow
---

# Start the Workflow Test Console locally

```bash
python .claude/skills/start-wfc/start_wfc.py          # start
python .claude/skills/start-wfc/start_wfc.py --stop   # stop what it started
```

It starts, in order, each only if its port is free (a port already in use is reported and left alone, never killed):

| Service | Port | Notes |
|---|---|---|
| Temporal dev server | 7233 | `temporal server start-dev --headless` (CLI: `winget install Temporal.TemporalCLI`); without it nothing is evaluated or sent |
| user-service | 8003 | `ENVIRONMENT=local`, one key per caller |
| configurator-service | 8010 | `CONFIGURATOR_ALLOW_DEV_ACTOR=true` |
| workflow runner (WFR) | 8004 | `services/mckesson-onboard-workflow-runner/scripts/dev-start.ps1` (console API on, Temporal engine) |
| bff-internal | 8001 | `PASSWORD_LOGIN=true`, `SESSION_BACKEND=db`, `WF_RUNNER_UI=true`; its `.env` is not edited, the process environment overrides it |
| web-internal | 5174 | Vite |

Before the first start it also seeds the mock administrator in the database (see Rules).

Then sign in at `http://localhost:5174/login/ba` (email + password, the same sign-in as dev and QA) and open `http://localhost:5174/internal/admin/console`.

## Rules

- The database URL is read from `DATABASE_URL`, else from `apps/mckesson-onboard-bff-internal/.env`, and goes to the children through their environment only. Never print it or write it to a file. The service keys in the script are local development keys, not secrets.
- Logs: `logs/wfc-<service>.log` (runner: `logs/worker-dev.log`), git-ignored. The process ids it started are in `logs/wfc-pids.json`; `--stop` ends only those.
- Stop only what you started. Do not run it twice at once.
- For a clean database run the `reset-local-db` skill first (and stop the services before it).
- Sign-in is the dev/QA password sign-in (ADR-0009), allowed locally with `ENVIRONMENT=local`: bff-internal runs with `PASSWORD_LOGIN=true`, `SESSION_BACKEND=db`, `COOKIE_SECURE=false`. The users come from the `PWLOGIN_*` migrations that `reset-local-db` runs with `ENVIRONMENT=local`: `sree_admin@mck.com` chooses a password the first time (date of birth and two security answers, on `/login/ba`), and the `mckesson_<team>_<role>@mck.com` test users (including `mckesson_admin@mck.com`, `portal.admin`) have the shared dev/QA test password. The console needs `roles.manage` or `wf_runner.access`; `portal.admin` has it.
- If the runner dies with `ModuleNotFoundError` (for example `integration_core`), its virtualenv is stale: `poetry install` in `services/mckesson-onboard-workflow-runner`, then run the skill again.
- Lookups, document scan and check, invitations and most rules are simulated by the runner locally; say so, never present a mock result as real.
