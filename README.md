# McKesson — Customer Onboarding Transformation

PoC repository for the McKesson customer onboarding transformation. 5-day build sprint, 4-person team driving Claude Code agents across 7 parallel lanes.

**GitHub:** [AccolitedigitalIndia/McKesson-Project-Onboarding](https://github.com/AccolitedigitalIndia/McKesson-Project-Onboarding)
**Default branch:** `dev`
**Figma:** [McKesson UI Design](https://www.figma.com/design/96MJl0mMhnoRyRWy7almG7/McKesson-UI-Design) (requires Bounteous org Dev seat)

---

## Key documentation

| Doc                                                                                                            | What it is                                                                                                          |
| -------------------------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------- |
| [`knowledge/context/poc-scope.md`](knowledge/context/poc-scope.md)                                             | **Source of truth** — 5-day PoC scope, archetypes, timeline, success criteria                                       |
| [`knowledge/implementation-plans/poc-task-breakdown.md`](knowledge/implementation-plans/poc-task-breakdown.md) | Task breakdown — 7 lanes, 38 tasks, dependency map, Figma MCP strategy                                              |
| [`knowledge/implementation-plans/team-allocation.md`](knowledge/implementation-plans/team-allocation.md)       | 4-person team allocation with daily coordination model                                                              |
| [`knowledge/architecture-decisions/`](knowledge/architecture-decisions/)                                       | ADRs — 0001 (Okta for auth), 0002 (agent quality frameworks)                                                        |
| [`starter-framework/`](starter-framework/)                                                                     | 26 vendored platform capability specs. Read [`PROJECT-OVERRIDES.md`](starter-framework/PROJECT-OVERRIDES.md) first. |
| [`knowledge/README.md`](knowledge/README.md)                                                                   | Full index of all knowledge docs                                                                                    |

---

## Prerequisites

Install these before cloning. Versions are what the project is built against — close equivalents are fine. Instructions cover **macOS** and **Windows**.

| Tool        | Version    | macOS                                                                     | Windows                                                                                       |
| ----------- | ---------- | ------------------------------------------------------------------------- | --------------------------------------------------------------------------------------------- |
| **Git**     | 2.x        | Preinstalled (or [git-scm.com](https://git-scm.com))                      | [git-scm.com](https://git-scm.com/download/win) — install Git Bash                            |
| **Node.js** | LTS (22.x) | [nodejs.org](https://nodejs.org) or `nvm install --lts`                   | [nodejs.org](https://nodejs.org) or [nvm-windows](https://github.com/coreybutler/nvm-windows) |
| **pnpm**    | 9.x        | `npm install -g pnpm`                                                     | `npm install -g pnpm`                                                                         |
| **Python**  | 3.11+      | [python.org](https://www.python.org/downloads/)                           | [python.org](https://www.python.org/downloads/) — check "Add to PATH" during install          |
| **Poetry**  | 1.8+       | `pip install poetry`                                                      | `pip install poetry`                                                                          |
| **Docker**  | latest     | [Docker Desktop for Mac](https://www.docker.com/products/docker-desktop/) | [Docker Desktop for Windows](https://www.docker.com/products/docker-desktop/) (requires WSL2) |
| **tmux**    | any        | Preinstalled on macOS                                                     | Not required on Windows (remote-claude uses a different session manager)                      |
| **PyYAML**  | any        | `pip install pyyaml`                                                      | `pip install pyyaml`                                                                          |

**Windows notes:**

- Use **Git Bash** or **WSL2** for all terminal commands in this README. PowerShell works for most steps but SSH config and shell profile edits assume bash syntax.
- Docker Desktop requires **WSL2** enabled. Follow [Microsoft's WSL install guide](https://learn.microsoft.com/en-us/windows/wsl/install) if not already set up.
- SSH key paths use `~/.ssh/` which resolves to `C:\Users\<you>\.ssh\` in Git Bash.

### Claude Code

Follow the official install guide: **[docs.anthropic.com/en/docs/claude-code/setup](https://docs.anthropic.com/en/docs/claude-code/setup)**

Available as a CLI (terminal), desktop app (macOS / Windows), web app, and IDE extensions (VS Code, JetBrains). The setup guide covers installation, authentication, and platform-specific notes.

### cproj (worktree-based parallel dev)

**macOS / Linux:**

```bash
# Clone the cproj tool
git clone https://github.com/bigandslow/cproj.git ~/GitHub/cproj

# Install (copies to ~/.local/bin and ~/.local/share/cproj)
cd ~/GitHub/cproj && ./install.sh

# Verify
cproj --help
```

If `cproj: command not found` after install, add `~/.local/bin` to your PATH:

```bash
echo 'export PATH="$HOME/.local/bin:$PATH"' >> ~/.bashrc && source ~/.bashrc
```

**Windows (Git Bash / WSL2):**

```bash
# Clone the cproj tool
git clone https://github.com/cstrahorn/cproj.git ~/GitHub/cproj

# Install
cd ~/GitHub/cproj && ./install.sh

# If using Git Bash, add to PATH in ~/.bashrc
echo 'export PATH="$HOME/.local/bin:$PATH"' >> ~/.bashrc && source ~/.bashrc

# Verify
cproj --help
```

> **Note:** cproj requires Python 3.10+. On Windows, ensure `python3` or `python` is on your PATH and points to 3.10+.

---

## Clone

```bash
git clone https://github.com/AccolitedigitalIndia/McKesson-Project-Onboarding.git
cd McKesson-Project-Onboarding
git config user.email <your-work-email>      # per-repo, keeps work commits separate
```

---

## Project structure

```
mckesson/
├── .claude/
│   ├── agents/              # 3 Claude Code review agents (react, python, generic)
│   └── skills/general/         # Skills (claude-md-builder)
├── .cproj/
│   └── project.yaml            # cproj config (web-app, base=dev, port allocation)
├── .rc/
│   └── project.yaml            # remote-claude project config
├── knowledge/                  # Project documentation (scope, ADRs, plans, decks, evals)
│   ├── context/                #   PoC scope
│   ├── architecture-decisions/ #   ADRs (Okta, agent frameworks)
│   ├── evaluations/            #   Vendor evaluations
│   ├── implementation-plans/   #   Task breakdown, team allocation
│   └── decks/                  #   Stakeholder decks (PDF + PPTX)
├── starter-framework/          # 26 vendored platform capability specs + audit docs
│   ├── PROJECT-OVERRIDES.md    #   Read this first (Okta-for-WorkOS swap)
│   └── NN-<slug>.md            #   Individual specs
├── apps/                       # Application code
│   ├── web-customer/           #   TanStack Router + React 19 + Tailwind (customer onboarding)
│   ├── web-internal/           #   React 19 + Vite (internal experience; scaffold, no pages yet)
│   ├── bff-customer/           #   FastAPI + Python 3.11+ (customer onboarding)
│   └── bff-internal/           #   FastAPI + Python 3.11+ (internal experience; scaffold)
├── services/                   # Internal-only backends behind a BFF (see services/README.md)
│   └── example-service/        #   Blueprint: FastAPI + Postgres + Alembic (copy it to start a service)
│   ├── user-service/           #   Users, tenants, roles and permissions
│   └── invitation-service/     #   Invites a user via user-service + Okta
├── packages/                   # Shared packages
│   ├── js/
│   │   ├── api-types/          #   Zod schemas, API types, auth helpers
│   │   └── workflows/          #   Temporal adapter interfaces (placeholder)
│   └── python/
│       └── schemas/            #   Pydantic models
├── infra/
│   └── pulumi/                 # Azure infrastructure (Pulumi TypeScript)
└── scripts/                    # Repo-wide tooling (codegen, winit, mypy runner)
```

---

## Running the app

```bash
pnpm winit                      # First-time setup (JS + Python deps, validate, build)
pnpm dev                        # Apply migrations (if DATABASE_URL is set), then start web + API in dev mode
pnpm build                      # Build JS + Python packages, then apply migrations (if DATABASE_URL is set)
pnpm verify                     # Full gate: lint, types, tests, migration tests, builds (no migrations run)
pnpm db:migrate                 # Apply the database migrations (needs DATABASE_URL)
pnpm test                       # Unit tests (Vitest + pytest, tests/)
pnpm test:int                   # Integration tests (pytest, itests/; need a throwaway database)
pnpm check:changed              # Fast incremental validation (changed files only)
```

`pnpm install` alone only installs JS/TS dependencies; `pnpm winit` additionally runs `poetry install` for every Python project (`apps/mckesson-onboard-bff-customer`, `apps/mckesson-onboard-bff-internal`, `packages/python/mckesson-onboard-shared-api`, `packages/python/mckesson-onboard-db`) and applies the database migrations when `DATABASE_URL` is set. See `packages/python/mckesson-onboard-db/README.md`.

### Testing

One layout in every project (`docs/testing-standard.md`, checked on every PR by `pnpm check:test-layout`): unit tests in `<project>/tests/` (no database, no network), integration tests in `<project>/itests/` (need a database or a running service), shared helpers in an importable `testing/` package and fixtures in the project-root `conftest.py`. No `unit`/`integration` subfolders of `tests/` and no `int-tests` folder.

`pnpm test` runs Vitest (web) and pytest (API) in parallel via turbo. The API test step also enforces a coverage gate: ≥80% line coverage on `apps/mckesson-onboard-bff-customer/src/app/{rules,workflows,workflow}/` (B1.8 acceptance). The gate's source list and threshold live in `apps/mckesson-onboard-bff-customer/pyproject.toml` under `[tool.coverage.*]`; test invocations stay short (`poetry run pytest --cov`).

CI runs the same `pnpm test` command, so the coverage gate is enforced on every PR. Pre-commit only covers lint, format, and per-file typecheck — the full suite runs in CI, not locally on every commit.

Tests for `apps/mckesson-onboard-bff-customer` are split into `apps/mckesson-onboard-bff-customer/tests/` (unit and in-process route tests, no database) and `apps/mckesson-onboard-bff-customer/itests/` (integration: needs `TEST_DATABASE_URL`, a throwaway PostgreSQL database; skipped without it). Shared helpers live in `apps/mckesson-onboard-bff-customer/testing/`; the root `conftest.py` fixtures apply to both. `tests/evals/` (live API) and `tests/logging_adr0005/` keep their own subfolders.

### Environment variables

```bash
cp apps/web-customer/.env.local apps/web-customer/.env   # or .env.dev
cp apps/mckesson-onboard-bff-customer/.env.local apps/mckesson-onboard-bff-customer/.env   # or .env.dev
cp apps/mckesson-onboard-bff-internal/.env.local apps/mckesson-onboard-bff-internal/.env   # or .env.dev
# Edit .env files with your values (ANTHROPIC_API_KEY, your Okta dev-org settings, etc.)
```

### Running the Workflow Test Console locally (profiles `local` and `local_mock`)

Two ready-made profiles start every service the console needs (Temporal, user-service, configurator-service, the workflow runner, bff-internal and web-internal). Both run with `ENVIRONMENT=local`; they differ only in how bff-internal signs people in and where the dashboard cases come from.

| | `local` (the default) | `local_mock` |
|---|---|---|
| What it is | The same setup as dev and QA, on your machine | A quick run with nothing real behind it |
| Sign-in | Email + password at `http://localhost:5174/login/ba` (`PASSWORD_LOGIN=true`, ADR-0009) | Mock staff sign-in: `http://localhost:5174/auth/login?login_hint=admin@mckesson.example` |
| Sessions | In the database (`SESSION_BACKEND=db`) | In memory |
| Dashboard cases | From your database (`CASE_SOURCE=db`) | Mock cases (`CASE_SOURCE=mock`) |
| Needs first | `reset-local-db` (creates the sign-in users and their permissions) | `reset-local-db` too (the `portal.admin` role and the McKesson tenant); the script then gives the mock administrator a database row, and stops before starting anything if they are missing |

```bash
# one-time: a clean local database (drops and recreates the database named exactly `mckasson_dev` on this machine, migrates, seeds, publishes the workflow)
cd services/mckesson-onboard-workflow-runner
poetry run python ../../.claude/skills/reset-local-db/reset_local_db.py --yes
cd ../..

python .claude/skills/start-wfc/start_wfc.py                        # profile local
python .claude/skills/start-wfc/start_wfc.py --profile local_mock   # profile local_mock
python .claude/skills/start-wfc/start_wfc.py --stop                 # stop what the script started
```

- Prerequisites: the Temporal CLI (`winget install Temporal.TemporalCLI`), a local PostgreSQL with `DATABASE_URL` set (in the environment or in `apps/mckesson-onboard-bff-internal/.env`), and `poetry install` done for the Python projects. The scripts never print or write the database URL, and refuse a database host that is not this machine (and a reset of any database not named `mckasson_dev`, unless `--confirm-name <name>` repeats the name: a port-forward to a shared database also looks like localhost, so close it first).
- An existing local database must be recreated with `reset-local-db`: the `PWLOGIN_*` and `WFRUNNER_0001` revisions were edited to also run with `ENVIRONMENT=local`, and a database already at head never re-runs them.
- `local` users: `sree_admin@mck.com` chooses a password on first sign-in (date of birth and two security answers); the `mckesson_<team>_<role>@mck.com` test users, including `mckesson_admin@mck.com` (`portal.admin`), have the shared dev/QA test password; `ASSIGN_0001` adds `ps_onb_tl`, `ps_onb_spec`, `ses_onb_tl` and `ses_onb_spec` (`@mck.com`, Team Lead and Specialist of Provider Solutions and SES) with the same password.
- `local_mock`: only `admin@mckesson.example` can open the console; other mock users sign in but get 403 there.
- The console is at `http://localhost:5174/internal/admin/console`. The workflow runner always listens on port 8004.
- Logs are in `logs/wfc-<service>.log` (runner: `logs/worker-dev.log`). To change profile, stop first (`--stop`) and start again: a service that is already running is left as it is.
- Lookups, document scans, invitations and most rules are simulated by the runner locally.

The scripts and their rules are in `.claude/skills/start-wfc/SKILL.md` and `.claude/skills/reset-local-db/SKILL.md`.

### Running on local Kubernetes (multi-node)

All four workloads (2 web apps, 2 BFFs) can run as separate Deployments (with PostgreSQL) on a local 3-node kind cluster, on the same ports as `pnpm dev`. Needs only Docker Desktop. See [infra/k8s/local/README.md](infra/k8s/local/README.md); quick start: `./infra/k8s/local/kind-local up` (macOS/Linux) or `infra\k8s\local\kind-local up` (Windows).

### Running the frontend against a remote backend

To run `web-customer` locally against a deployed BFF (e.g. Azure), use the opt-in Vite dev proxy. It forwards `/api/*` to the target and strips the `Origin` header, so the remote `CORS_ORIGINS` doesn't need to allow localhost:

```bash
cd apps/web-customer
API_PROXY_TARGET=<bff-url> VITE_API_BASE_URL=/api pnpm dev
```

Replace `<bff-url>` with the remote BFF origin (e.g. `http://api.example.com`). Both variables are required. The proxy only activates when `API_PROXY_TARGET` is set, and only applies to the dev server, not `vite build`. There is no mock sign-in: sign in through the remote BFF as a real (Okta) user.

---

## Parallel development (cproj worktrees)

This repo is configured for `cproj` so multiple branches can run side-by-side in independent git worktrees with non-colliding port ranges. Configuration lives in `.cproj/project.yaml`.

```bash
# Spin up a new worktree off dev (auto-allocates a port offset)
cproj new feature/<short-name>

# See active worktrees
cproj list

# Sync .env files from this checkout into a worktree after they change
cproj sync-env

# Drop a worktree once its branch is merged
cproj cleanup
```

Worktrees land under `~/.cache/cproj-workspaces/mckesson/<branch>-<timestamp>/`. Each worktree gets its own `.cproj/ports.env` (`CPROJ_PORT_OFFSET`) so the web app, API, Temporal UI, etc. each get a unique local port.

---

## Sandboxed Claude sessions (remote-claude)

Each cproj worktree automatically starts a sandboxed Claude Code session in a local Docker container via [remote-claude](https://github.com/bigandslow/remote-claude). This keeps Claude's file access scoped to the worktree and avoids environment conflicts between branches.

### Prerequisites

- Python 3.10+
- Docker (running)
- tmux
- PyYAML (`pip install pyyaml`)

### One-time setup

```bash
# 1. Clone remote-claude
git clone https://github.com/bigandslow/remote-claude.git ~/GitHub/remote-claude

# 2. Add the rc alias to your shell profile (~/.bashrc or ~/.zshrc)
echo 'alias rc="$HOME/GitHub/remote-claude/rc.py"' >> ~/.bashrc
source ~/.bashrc

# 3. Build the Docker image
rc build

# 4. Run interactive setup (configures auth, skips onboarding prompts)
rc setup

# 5. Add GitHub to rc's allowed network domains
#    Edit ~/.config/remote-claude/config.yaml and add under network.allowed_domains:
#      - github.com
#      - api.github.com
```

### Per-project init (already done for this repo)

The repo ships with `.rc/project.yaml` and a cproj custom action that auto-starts an rc session on `cproj new`. No per-project setup is needed after the one-time steps above.

### Manual usage

```bash
# Start a session for an existing worktree
rc start ~/.cache/cproj-workspaces/mckesson_feature/<worktree-dir>

# List running sessions
rc ls

# Attach to a session (partial name match works)
rc a <name>

# Kill a session
rc kill <name>
```
