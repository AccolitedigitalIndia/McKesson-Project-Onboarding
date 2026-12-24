# Start the workflow runner (a guide for Claude)

Use this when the user asks you to start, restart, stop or reset the workflow runner (the
`workflow-runner` service and its test screen) on any machine. Follow the steps in order, check each
result, and stop to ask when a step says to. The runner is for **development and testing only**.

## What you get

| | |
|---|---|
| Service | `services/mckesson-onboard-workflow-runner` (FastAPI, port **8004**, always the same port) |
| Test console | in `web-internal`: `/internal/admin/console` (needs `bff-internal` with `WF_RUNNER_UI=true` and the runner's `WORKER_CONSOLE_API`; the runner itself serves no page). The runner answers on `http://localhost:8004`, the local dev token is `dev-token-0123456789-abcdefgh` (not a secret) |
| Needs | Python 3.11+, [Poetry](https://python-poetry.org), PostgreSQL (a local database), `curl` |
| Log | `logs/worker-dev.log` and `logs/worker-dev.err.log` in the repo root (git-ignored) |

Run every command from `services/mckesson-onboard-workflow-runner` unless it says otherwise.

To bring up every service the Workflow Test Console needs (not only the runner), use the `start-wfc` skill
(`python .claude/skills/start-wfc/start_wfc.py [--profile local|local_mock]`): profile `local` is the same as dev and
QA (password sign-in, database cases; run the `reset-local-db` skill first), `local_mock` uses the mock sign-in and
mock cases. See the root README.

## Rules for you

1. **Never write the database password into a file, a script, a commit or your answer.** It goes only in the
   `DATABASE_URL` environment variable, for the command that needs it. Show the user the URL with the password hidden.
2. **Do not reset a database without asking.** A reset deletes every onboarding in it. Starting or restarting does not.
3. **Use a local database.** `dev_db.py reset` refuses one that is not on this machine. Do not point it at a shared one.
4. **Port 8004 only.** If something else holds it, stop that (see "Stop"), do not pick another port.
5. **Say what is simulated.** The lookups, document scan and check, invitation, notices and most business rules are
   mocks. Do not describe a mock result as a real one.
6. **Do not commit.** The user does.

## 1. Check the machine

```bash
python --version        # 3.11 or newer
poetry --version
curl --version
```

Ask the user for the database, unless you already know it: *"Which PostgreSQL database should the runner use?
I need host, port, database name, user and password (the password is only kept in this session)."*
Build the URL and keep it in the environment, not in a file:

```bash
# macOS, Linux, Git Bash
export DATABASE_URL='postgresql://USER:PASSWORD@localhost:5432/DBNAME'
```
```powershell
# Windows PowerShell
$env:DATABASE_URL = 'postgresql://USER:PASSWORD@localhost:5432/DBNAME'
```

Check that it connects and that PostgreSQL is recent enough (13 or newer; the project is built for 18):

```bash
poetry run python scripts/dev_db.py check
```

If the database does not exist, ask the user, then create it (for example `CREATE DATABASE mckesson_dev;`).
The user needs the `btree_gist` extension available (it ships with PostgreSQL).

## 2. First time on this machine: install, migrate, seed

```bash
poetry install                                   # the worker and the two packages it uses
poetry run python -m alembic -c ../../packages/python/mckesson-onboard-db/alembic.ini upgrade head
poetry run python scripts/dev_db.py seed         # loads and publishes the workflow (needs an empty one)
```

- `upgrade head` builds the schema. It can also be run from the repo root with `pnpm db:migrate`
  (that reads `DATABASE_URL`, or `apps/mckesson-onboard-bff-customer/.env`).
- `seed` loads the Provider Solutions workflow from `itests/db` and publishes version 1. It says
  *"already seeded and published"* if it was done before. That is fine: go to step 3.

## 2b. The two services the runner calls (start them first)

The runner reads no `onboard.*` and no `config.*` table: it needs the **user-service** (port 8003) and the
**configurator-service** (port 8010) running on the same database. Without them every case view, owner pick, permission
check and event evaluation answers 503 (`identity_unavailable` / `config_unavailable`).

```bash
# from the repo root, two terminals (the keys are local development keys only; the runner's defaults in
# dev-start match them: user-service needs a "workflow-runner" and a "configurator-service" entry in USER_SERVICE_TOKENS,
# configurator-service a "workflow-runner" and a "bff-internal" entry in CONFIGURATOR_SERVICE_TOKENS)
pnpm --filter @mckesson/user-service dev            # port 8003
pnpm --filter @mckesson/configurator-service dev    # port 8010
```

Each reads its own `.env` (see its README for the variables); `DATABASE_URL` is the same database.

## 3. Start

```powershell
# Windows PowerShell
.\scripts\dev-start.ps1
```
```bash
# macOS, Linux
./scripts/dev-start.sh
```

Both set the usual development switches for you (test screen on, controller and executor on, adapters
`manual`, rules `mock`, the local dev token) and wait until the worker answers. They print the test
page address. On success you should see `workflow-runner is running on port 8004`.

Check it yourself:

```bash
curl -s -o /dev/null -w "%{http_code}\n" http://localhost:8004/ready          # 200
curl -s -H "X-Service-Token: dev-token-0123456789-abcdefgh" http://localhost:8004/cases   # [] or a list
```

Then tell the user the page address, and that the **Read me** tab explains how to use it.

## Stop, and restart after a code change

An old instance keeps its old code and keeps claiming events from the database, so always stop before
you start again.

```powershell
.\scripts\dev-stop.ps1; .\scripts\dev-start.ps1      # Windows
```
```bash
./scripts/dev-stop.sh && ./scripts/dev-start.sh      # macOS, Linux (Git Bash on Windows has no pgrep: use the .ps1)
```

A restart keeps the database as it is. If the code you changed also changed the schema or the seed
data (`migrations/versions/WFE_0001...`, `itests/db/*.sql`), a restart is not enough: it needs a reset.

## Reset (asks first)

Only when the user asks for a reset, or the schema or seed changed and they agree. It wipes every
onboarding, task, inbox and outbox row of that database, and every user, role assignment and tenant too.

```bash
poetry run python scripts/dev_db.py reset --yes
```

It downgrades the database to `base` (every schema the baseline created is dropped), applies the
migrations and seeds again; the dev and QA test users come back where their revisions run. Then restart the worker (stop, then start).

## Try an onboarding

On the test page: **Start an onboarding**, press *Fire start event*, then work through the events the
**Workflows** tab offers (approve the contact task, approve the launch task, fire "customer signed in").
Customer documents are uploaded from the "Upload ..." task: a file name containing `virus` fails the
scan, and one containing `bad`, `fail` or `blurry` fails the check.

## When something is wrong

| You see | Likely cause and what to do |
|---|---|
| `DATABASE_URL is not set` | The variable is only set in a shell that has ended. Set it again in this command's shell. |
| `Port 8004 is already in use` | An old worker. Run the stop script, then start. If it still holds the port, something else owns it: ask the user. |
| The worker never answers `/ready` | Read `logs/worker-dev.err.log` (the last 20 lines). Common: wrong password, database missing, migrations not applied. |
| `relation ... does not exist`, or a column is missing | Migrations are not applied, or are older than the code: run `upgrade head`. If it says a column or seed is missing, a reset is needed (ask). |
| `seed`: already seeded and published | Normal. Use `reset --yes` only if the user wants a clean start. |
| `reset`: not on this machine | The database is remote. Do not add `--allow-remote` unless the user says so. |
| Page loads but nothing starts after an event | The controller or executor is off: start without `--no-consumer` / `--no-executor`, and check `logs/worker-dev.log`. |
| `poetry install` fails | Check the Python version (3.11+), and that you ran it in `services/mckesson-onboard-workflow-runner`. |

## Where to read more

- `README.md` in this folder: how the worker works, every setting (`WORKER_*`), the API.
- The **Read me** tab of the test page: a short guide for product, dev and QA.
- `designdocs/wf/Event_Driven_Workflow_Model.html`: the design and the open questions.
