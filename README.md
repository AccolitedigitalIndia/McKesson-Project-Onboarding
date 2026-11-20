# McKesson — Customer Onboarding Transformation

PoC repository for the McKesson customer onboarding transformation. 5-day build sprint, 4-person team driving Claude Code agents across 7 parallel lanes.

**Bitbucket:** TODO — update once the new `mckesson` repo is pushed to Bitbucket
**Default branch:** `develop`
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

## Bitbucket access (one-time setup)

The `hs2studio` workspace is SSO-enforced via Microsoft Entra, so password auth doesn't work for git. Use SSH with a dedicated work key.

These commands work in **Terminal (macOS)** or **Git Bash (Windows)**.

```bash
# 1. Generate a dedicated key
ssh-keygen -t ed25519 -f ~/.ssh/id_ed25519_bitbucket_work -C "<your-work-email> bitbucket-work"

# 2. Add a host entry to ~/.ssh/config
#    (On Windows with Git Bash, ~/.ssh/ maps to C:\Users\<you>\.ssh\)
cat >> ~/.ssh/config <<'EOF'

Host bitbucket.org
  HostName bitbucket.org
  User git
  IdentityFile ~/.ssh/id_ed25519_bitbucket_work
  IdentitiesOnly yes
EOF

# 3. Copy the public key
#    macOS:
pbcopy < ~/.ssh/id_ed25519_bitbucket_work.pub
#    Windows (Git Bash):
#    cat ~/.ssh/id_ed25519_bitbucket_work.pub | clip
#    Windows (PowerShell):
#    Get-Content "$env:USERPROFILE\.ssh\id_ed25519_bitbucket_work.pub" | Set-Clipboard

# 4. In Bitbucket, go to:
#    Personal settings → SSH keys → Add key  (paste, save)
#    IMPORTANT: Use "Personal settings", NOT "Repository settings → Access keys"
#    (Access keys are read-only — you won't be able to push)

# 5. Verify the connection
ssh -T git@bitbucket.org      # expect: "logged in as <your-username>"
```

## Clone

```bash
git clone git@bitbucket.org:hs2studio/mckesson.git   # TODO: confirm actual repo slug
cd mckesson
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
│   └── project.yaml            # cproj config (web-app, base=develop, port allocation)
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
│   └── example-service/        #   Reference scaffold only — not wired up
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
pnpm test                       # Run all tests (Vitest + pytest)
pnpm check:changed              # Fast incremental validation (changed files only)
```

`pnpm install` alone only installs JS/TS dependencies; `pnpm winit` additionally runs `poetry install` for every Python project (`apps/bff-customer`, `apps/bff-internal`, `packages/python/schemas`, `packages/python/db-migrations`, `services/example-service`) and applies the database migrations when `DATABASE_URL` is set. See `packages/python/db-migrations/README.md`.

### Testing

`pnpm test` runs Vitest (web) and pytest (API) in parallel via turbo. The API test step also enforces a coverage gate: ≥80% line coverage on `apps/bff-customer/src/app/{rules,workflows,workflow}/` (B1.8 acceptance). The gate's source list and threshold live in `apps/bff-customer/pyproject.toml` under `[tool.coverage.*]`; test invocations stay short (`poetry run pytest --cov`).

CI runs the same `pnpm test` command (per `bitbucket-pipelines.yml`), so the coverage gate is enforced on every PR. Pre-commit only covers lint, format, and per-file typecheck — the full suite runs in CI, not locally on every commit.

Tests for `apps/bff-customer` are split into `apps/bff-customer/tests/unit/` and `apps/bff-customer/tests/integration/`. The line: anything that boots the FastAPI app (via `TestClient` or `create_app()`) is integration; everything else is unit. Fixtures in `apps/bff-customer/tests/conftest.py` inherit into both subdirs.

### Environment variables

```bash
cp apps/web-customer/.env.example apps/web-customer/.env
cp apps/bff-customer/.env.example apps/bff-customer/.env
cp apps/bff-internal/.env.local apps/bff-internal/.env   # or .env.dev
# Edit .env files with your values (ANTHROPIC_API_KEY, mock Okta config, etc.)
```

### Running on local Kubernetes (multi-node)

All five workloads (2 web apps, 2 BFFs, `example-service`) can run as separate Deployments (with PostgreSQL) on a local 3-node kind cluster, on the same ports as `pnpm dev`. Needs only Docker Desktop. See [infra/k8s/local/README.md](infra/k8s/local/README.md); quick start: `./infra/k8s/local/kind-local up` (macOS/Linux) or `infra\k8s\local\kind-local up` (Windows).

### Running the frontend against a remote backend

To run `web-customer` locally against a deployed BFF (e.g. Azure), use the opt-in Vite dev proxy. It forwards `/api/*` to the target and strips the `Origin` header, so the remote `CORS_ORIGINS` doesn't need to allow localhost:

```bash
cd apps/web-customer
API_PROXY_TARGET=<bff-url> VITE_API_BASE_URL=/api pnpm dev
```

Replace `<bff-url>` with the remote BFF origin (e.g. `http://api.example.com`). Both variables are required. The proxy only activates when `API_PROXY_TARGET` is set, and only applies to the dev server, not `vite build`. With mock auth on the remote (`ENVIRONMENT=dev`, `MOCK_AUTH=true`), sign in as `demo@example.com` to see the seeded sessions.

---

## Parallel development (cproj worktrees)

This repo is configured for `cproj` so multiple branches can run side-by-side in independent git worktrees with non-colliding port ranges. Configuration lives in `.cproj/project.yaml`.

```bash
# Spin up a new worktree off develop (auto-allocates a port offset)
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

# 5. Add Bitbucket to rc's allowed network domains
#    Edit ~/.config/remote-claude/config.yaml and add under network.allowed_domains:
#      - bitbucket.org
#      - api.bitbucket.org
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
