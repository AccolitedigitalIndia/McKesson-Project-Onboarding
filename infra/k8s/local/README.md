# Local Kubernetes (multi-node) setup

Runs every workload in its own Deployment on a local 3-node cluster
([kind](https://kind.sigs.k8s.io/): Kubernetes IN Docker) on top of Docker
Desktop, with PostgreSQL in the same cluster. Everything for this local environment
lives in `infra/k8s/local/` (manifests, kind config, toolbox, wrappers, and this
guide); it is deliberately separate so it can't be mistaken for shared or
production manifests.

**The only thing you install is Docker Desktop.** `kind`, `kubectl`, and the
helper script run inside a small throw-away "toolbox" container that the
`kind-local` wrapper starts for you. No Node, pnpm, Python, PowerShell, kind, or
kubectl needed. It works the same on Windows, macOS, and Linux, and needs no AI
tooling.

## At a glance

```bash
./infra/k8s/local/kind-local up       # macOS / Linux   (first run: ~5-10 min)
infra\k8s\local\kind-local up         # Windows (cmd or PowerShell: runs infra\k8s\local\kind-local.cmd)
```

> **Shorthand used in this guide:** `kind-local <cmd>` means the wrapper above
> (`./infra/k8s/local/kind-local <cmd>` on macOS/Linux,
> `infra\k8s\local\kind-local <cmd>` on Windows). It works from any directory. To
> type just `kind-local`, run from the repo root
> `alias kind-local=./infra/k8s/local/kind-local` (macOS/Linux), or
> `cd infra\k8s\local` (Windows).

Then open http://localhost:5173 and http://localhost:5174.

| Workload          | Source                     | Pod port | Local URL (same as `pnpm dev`)        |
| ----------------- | -------------------------- | -------- | ------------------------------------- |
| `web-customer`    | `apps/web-customer`        | 8080     | http://localhost:5173                 |
| `web-internal`    | `apps/web-internal`        | 8080     | http://localhost:5174                 |
| `bff-customer`    | `apps/bff-customer`        | 8000     | http://127.0.0.1:8000/docs            |
| `bff-internal`    | `apps/bff-internal`        | 8001     | http://127.0.0.1:8001/docs            |
| `example-service` | `services/example-service` | 8002     | http://127.0.0.1:8002/docs            |
| `postgres`        | `postgres:16-alpine`       | 5432     | `127.0.0.1:5433` (user/db `mckesson`) |

Each app Deployment currently runs **1 replica** (`replicas:` in
`infra/k8s/local/manifests/<svc>.yaml`; the manifests include a pod-spread rule, so
raising it to 2 spreads pods across the two worker nodes). Postgres is always a
single pod (see [Known limitations](#known-limitations)).

```
browser ──localhost:5173──▶ kind node (hostPort) ──▶ NodePort 30173 ──▶ Service web-customer ──▶ pod(s)
         (5174→30174, 8000→30800, 8001→30801, 8002→30802, 5433→30543 follow the same pattern)

kind cluster "mckesson":  control-plane  |  worker-1  |  worker-2
bff-customer ──▶ postgres.mckesson.svc.cluster.local:5432   (in-cluster, PersistentVolume)
```

Host ports are identical to local dev, so **no Okta redirect URI or CORS changes
are needed** (`http://localhost:5173/auth/callback` and
`http://localhost:5174/auth/callback` are already registered). Always open the web
apps on `localhost`, not `127.0.0.1`.

## How the toolbox works

`kind-local <cmd>` (the `infra/k8s/local/kind-local` or `infra/k8s/local/kind-local.cmd` wrapper) runs `docker compose -f infra/k8s/local/toolbox.compose.yaml run --rm toolbox <cmd>`.
That starts a short-lived container (Alpine + bash + docker CLI + `kind` + `kubectl`) with:

- the repo mounted at `/repo`, and
- your Docker Desktop engine's socket mounted, so `docker build` and `kind create`
  act on your Docker Desktop. **The kind nodes are normal containers next to the
  toolbox, not inside it.**

The toolbox is not part of the cluster (never shows in `kubectl get pods/nodes`)
and is deleted when the command ends. Your host's `~/.kube` is untouched. The
first run builds the toolbox image (~1 min); rebuild it after editing
`infra/k8s/local/toolbox/Dockerfile` with
`docker compose -f infra/k8s/local/toolbox.compose.yaml build`.

| Path (under `infra/k8s/local/` unless noted)              | Purpose                                                                                                      |
| --------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------ |
| `kind-local`, `kind-local.cmd`                            | One-line wrappers (macOS/Linux, Windows)                                                                     |
| `toolbox.compose.yaml`                                    | Runs the toolbox container (compose service `toolbox`)                                                       |
| `toolbox/Dockerfile`                                      | Toolbox image: bash, docker CLI, `kind`, `kubectl` (checksum-verified)                                       |
| `toolbox/local-cluster.sh`                                | The script holding all the logic (runs inside the toolbox)                                                   |
| `kind-config.yaml`                                        | 1 control-plane + 2 workers, host-port mappings                                                              |
| `manifests/*.yaml`                                        | Kustomize manifests, one file per service, named after the service; `postgres.yaml` = StatefulSet + Services |
| `jobs/db-migrate.yaml`                                    | One-shot Job on its own image (`db-migrate`): `alembic upgrade head`; no service involved                    |
| `jobs/bff-customer-seed.yaml`                             | One-shot Job (bff-customer image): seed the demo customers                                                   |
| `.backups/postgres/`                                      | Your manual DB dumps (gitignored)                                                                            |
| `infra/docker/web.Dockerfile` (repo path)                 | Shared image build for both Vite SPAs (nginx, non-root)                                                      |
| `apps/*/Dockerfile`, `services/*/Dockerfile` (repo paths) | Python service images (non-root, Poetry, uvicorn)                                                            |

Two naming notes:

- **Why one Dockerfile for the SPAs but one per Python service:** the two Vite apps
  build identically and differ only by the `APP` build argument, so they share
  `infra/docker/web.Dockerfile` (its `web.Dockerfile.dockerignore` follows the BuildKit
  convention). Each Python service has different dependencies and its own Dockerfile.
- **`mckesson` vs `onboard`:** `mckesson` names the cluster, namespace, and images.
  `onboard` is the codebase's internal project name (the `@onboard/*` npm packages,
  the `onboard-*` Python packages and the non-root OS user in the Python images).

## Prerequisites

1. **Docker Desktop**, running.
   - Windows: WSL2 backend, **Linux containers**.
   - Settings → Resources: at least **4 CPUs / 8 GB RAM** (3 nodes + builds are heavy).
   - Do **not** need to enable Docker Desktop's built-in Kubernetes.
2. **The repository** (git clone). Nothing else to install.
3. **Env file for the customer API** (holds secrets, gitignored). Get the real
   values from a teammate:

   ```bash
   cp apps/bff-customer/.env.local apps/bff-customer/.env      # Windows: copy ...
   # fill in OIDC_*, ANTHROPIC_API_KEY, etc.
   ```

   Web apps: `apps/web-*/.env` (copy from `.env.local` if missing) supplies the
   Okta issuer/client ID baked into the images at build time. The example files
   already contain the (non-secret) values.

4. **Free host ports** 5173, 5174, 8000, 8001, 8002, 5433. **Stop `pnpm dev` and
   any local uvicorn first**, or cluster creation fails with "port is already
   allocated". (Your local Postgres on 5432 is fine; the cluster uses 5433.)

## Quick start

```bash
kind-local up
```

If the wrapper says "permission denied": `chmod +x infra/k8s/local/kind-local` once (or `sh infra/k8s/local/kind-local up`).

`up` does, in order: create the cluster → build all 5 images → load them into
the nodes → create Secrets (`bff-customer-env` from your `.env`, a random Postgres
password, the in-cluster `DATABASE_URL`) → apply manifests → start Postgres →
run the DB migration + seed Job → wait for rollouts → print the URLs.

Then do the one-time [user linking](#first-time-data-setup-once-the-cluster-is-up),
and open the web apps.

### Command reference

| Command                                                  | What it does                                                                              |
| -------------------------------------------------------- | ----------------------------------------------------------------------------------------- |
| `kind-local up`                                          | Everything above, from nothing to running                                                 |
| `kind-local status`                                      | Pods, services, URLs                                                                      |
| `kind-local redeploy [svc]`                              | Rebuild + load + restart one service (or all). Use after code changes.                    |
| `kind-local build [svc]` / `kind-local load [svc]`       | Just build / just load images into the nodes                                              |
| `kind-local secrets`                                     | Re-create Secrets (after editing `apps/bff-customer/.env`)                                |
| `kind-local deploy`                                      | Apply manifests, run migration, wait for rollouts                                         |
| `kind-local migrate`                                     | Re-run the `db-migrate` Job (`alembic upgrade head`), then the customer seed (idempotent) |
| `kind-local psql`                                        | SQL shell in the Postgres pod                                                             |
| `kind-local link-user --email E --customer C [--role R]` | Let an Okta user access a customer (step 3 below)                                         |
| `kind-local db-backup`                                   | **Manual** dump to `infra/k8s/local/.backups/postgres/*.sql.gz`                           |
| `kind-local db-restore [file]`                           | **Manual** restore (newest by default)                                                    |
| `kind-local kubectl <args>`                              | Run `kubectl` against the cluster (no local kubectl needed)                               |
| `kind-local kubeconfig`                                  | Write `infra/k8s/local/.kubeconfig` so your own kubectl can reach the cluster             |
| `kind-local shell`                                       | Bash with kubectl/kind/docker already pointed at the cluster                              |
| `kind-local down [--yes]`                                | **Delete** the cluster and its Postgres data (back up first)                              |
| `kind-local help`                                        | List commands                                                                             |

`svc` is one of `web-customer web-internal bff-customer bff-internal example-service`.

## Verify

```bash
kind-local status
kind-local kubectl get nodes                        # 3 Ready
kind-local kubectl -n mckesson get deploy,sts,pvc   # all READY, PVC Bound
kind-local kubectl -n mckesson get job db-migrate bff-customer-seed   # COMPLETIONS 1/1 each
kind-local psql                                     # then:  \dt   (customers, customer_users, ...)
curl http://127.0.0.1:8000/health            # {"status":"ok",...}   (also :8001, :8002)
```

Then open the web URLs and sign in with Okta.

> Everywhere below, `kubectl ...` is shown plainly, but **a kubectl installed on
> your own machine is not connected to this cluster** (the connection settings live
> only inside the toolbox). Prefix it with `kind-local`, e.g.
> `kind-local kubectl -n mckesson get pods`, or connect your own kubectl with
> [`kind-local kubeconfig`](#using-your-own-kubectl-optional). Plain `kubectl` otherwise
> fails with `dial tcp 127.0.0.1:8080: connectex: ... actively refused`.

### Using your own kubectl (optional)

If you have `kubectl` installed and want to type plain `kubectl ...`, export a
kubeconfig that works from your machine, then point `KUBECONFIG` at it **in each
terminal where you want to use it** (from the repo root):

```
kind-local kubeconfig
```

```powershell
# PowerShell
$env:KUBECONFIG = "$PWD\infra\k8s\local\.kubeconfig"
kubectl -n mckesson get pods -o wide
```

```bash
# macOS / Linux
export KUBECONFIG="$PWD/infra/k8s/local/.kubeconfig"
kubectl -n mckesson get pods -o wide
```

(cmd.exe: `set KUBECONFIG=%CD%\infra\k8s\local\.kubeconfig`.) The file is gitignored and
contains cluster credentials. Re-run `kind-local kubeconfig` after recreating the cluster,
because the API port changes. Remember `-n mckesson`; without it `kubectl get pods`
shows the empty `default` namespace.

## First-time data setup (once the cluster is up)

Run after the pods are `Running`, to prepare the in-cluster database and give
your Okta user access. Steps 1 and 2 run as Jobs; step 3 runs **inside a
`bff-customer` pod**, which already has the in-cluster `DATABASE_URL`.

> `kind-local up` / `kind-local deploy` already run steps 1 and 2 through the
<<<<<<< HEAD
> `bff-customer-migrate` Job. Run them by hand only to re-run them. **Step 3 is
> always manual.**
>
> `example-service` has its own database, `example_service`, on the same Postgres
> server; it doesn't share `mckesson`, because each service's Alembic keeps its own
> `alembic_version`. `kind-local migrate` (run by `up` / `deploy`) creates it if
> it's missing and runs the `example-service-migrate` Job (`alembic upgrade head`).
> Its `DATABASE_URL` is the `example-service-db` Secret from `kind-local secrets`.
> `db-backup` / `db-restore` cover only the `mckesson` database.
=======
> `db-migrate` and `bff-customer-seed` Jobs. Run them by hand only to re-run
> them. **Step 3 is always manual.**
>>>>>>> wf-engine/impl

**1. Create the database schema.** The `db-migrate` Job applies the Alembic
migrations (tables such as `customers` and `customer_users`). It runs its own
image, `mckesson/db-migrate:local`, built from `packages/python/db-migrations`
only: no service image or code is involved. Safe to re-run.

**2. Load the seed customers.** The `bff-customer-seed` Job loads fixture
customers and insights (e.g. `cust-patel-ophthalmology`). Idempotent; never
touches user links. It needs the schema, so it runs after step 1.

```bash
kind-local migrate        # step 1, then step 2
```

Expected output: the Alembic log from `db-migrate`, then
`Seeded N customers and M insights.` from `bff-customer-seed`.

**3. Link your Okta user to a customer.** Pre-registers your login email as
`owner` of the customer, so `GET /me` returns it on first sign-in (the first
login binds your immutable Okta `sub` to the row). Replace
`<your-okta-login-email>` with the exact email you sign in with in Okta (without
the angle brackets), and change `cust-patel-ophthalmology` if they belong to a
different customer. The user must also be assigned to the Okta app in the Okta
admin console. Safe to re-run; repeat per person.

```bash
kind-local link-user --email <your-okta-login-email> --customer cust-patel-ophthalmology --role owner
```

(Equivalent raw command, if you prefer:
`kind-local kubectl -n mckesson exec deploy/bff-customer -- sh -c "cd /app && python scripts/link_user.py --email <your-okta-login-email> --customer cust-patel-ophthalmology --role owner"`.)

`--role` is `owner` or `member` (default). Order matters: migrate, then seed
(the customer must exist), then link. Check the result with `kind-local psql`:
`SELECT id FROM customers;` and `SELECT * FROM customer_users;`.

Keep the `cd /app`: the scripts use paths relative to `/app`.
If a script is missing, the image is stale: `kind-local redeploy bff-customer`.

> **User links live in the database.** They are lost if you delete the cluster
> without restoring a backup. See [Backup and restore](#backup-and-restore-manual).

## Database access

Postgres is published on **127.0.0.1:5433** (loopback only), so GUI tools and
`psql` on your machine can connect: host `127.0.0.1`, port `5433`, database and
user `mckesson`. Print the generated password with:

```bash
kubectl -n mckesson get secret postgres-credentials -o "go-template={{.data.POSTGRES_PASSWORD | base64decode}}"
```

Or skip all that with `kind-local psql`. The port mapping is created with the cluster:
if `kind-local cluster` warns that yours predates it, recreate the cluster (back up
first, below).

## Backup and restore (manual)

Nothing is backed up automatically. The database lives on a volume inside the
kind cluster, so **`kind-local down` (or deleting the cluster any other way) destroys
it.** Restarting Docker Desktop or your PC does not.

**Back up** (do this before `kind-local down`, upgrades, or anything risky):

```bash
kind-local db-backup
# -> infra/k8s/local/.backups/postgres/mckesson-20261030-142501.sql.gz   (in your repo folder, gitignored)
```

It is a plain SQL dump (schema + data, including Okta user links) made with
`pg_dump` inside the Postgres pod, and verified before it is kept.

**Typical flow: tear down and come back later**

```bash
kind-local db-backup      # 1. save the data
kind-local down           # 2. delete the cluster (asks to confirm; --yes skips)
...
kind-local up             # 3. recreate everything (fresh DB + seed customers)
kind-local db-restore     # 4. load the newest backup; re-applies migrations; restarts bff-customer
```

`kind-local db-restore mckesson-20261102-070248.sql.gz` restores a specific dump (just the
file name; a path like `infra/k8s/local/.backups/postgres/<file>` or Windows `.\infra\k8s\local\.backups\postgres\<file>`
also works). Restore **replaces** the current database contents and
asks for confirmation (`--yes` skips). Delete old dumps whenever you like.

`db-backup` and `db-restore` print what the database holds (customer count and
the Okta user links), and `db-restore` also tells you how many user links the
chosen file contains **before** it asks to confirm. Check those lines: a backup
showing `user_links = 0` was taken before the user was linked.

**User link missing after a restore?** Work through these in order:

1. `kind-local psql`, then
   `SELECT c.customer_code, u.invited_email, u.role, u.status, (u.okta_sub IS NOT NULL) AS bound FROM customer_users u JOIN customers c ON c.id = u.customer_id;`
   - **No rows:** the dump you restored had no link. Plain `kind-local db-restore` picks the
     **newest** file; if you ran `db-backup` _after_ recreating the cluster, the
     newest dump is the empty one. `ls infra/k8s/local/.backups/postgres` (Windows: `dir infra\k8s\local\.backups\postgres`)
     and restore the right one by name.
   - **Row present, wrong email:** the login email must match the `invited_email`
     (case-insensitive). Re-run `kind-local link-user` with the right one.
   - **Row present and correct:** the database is fine. Restart is already done by
     `db-restore`; sign out of the web app, clear its site data (the Okta session and
     tokens are cached in the browser), and sign in again.
2. Re-linking is always safe: `kind-local link-user --email <you> --customer <id> --role owner`.

Notes:

- Dumps contain customer and user data. Keep them on your machine; never commit
  or share them (`backups/` is gitignored).
- No passwords are stored in dumps; a new cluster gets a new random Postgres
  password, which the app reads from the cluster Secret automatically.
- A dump from an older schema is fine: `db-restore` runs the migrations afterwards.

## Day-to-day

| Task                             | Command                                                                                                                                                  |
| -------------------------------- | -------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Code changed in one service      | `kind-local redeploy bff-customer`                                                                                                                       |
| `apps/bff-customer/.env` changed | `kind-local secrets`, then `kind-local kubectl -n mckesson rollout restart deploy/bff-customer`                                                          |
| Change replica count             | edit `replicas:` in `infra/k8s/local/manifests/<svc>.yaml`, `kind-local deploy`; or temporarily `kubectl -n mckesson scale deploy/<svc> --replicas=2`    |
| Re-run migrations / re-seed      | `kind-local migrate` (after `kind-local build db-migrate` and `kind-local load db-migrate` if you added a migration)                                     |
| SQL shell                        | `kind-local psql`                                                                                                                                        |
| Logs                             | `kubectl -n mckesson logs deploy/<name> -f`                                                                                                              |
| Shell into a pod                 | `kind-local shell`, then `kubectl -n mckesson exec -it deploy/<name> -- sh` (nginx) / `bash` (python)                                                    |
| Wipe only the database           | `kind-local db-backup` (optional), then `kubectl -n mckesson delete sts postgres && kubectl -n mckesson delete pvc data-postgres-0`, `kind-local deploy` |
| Tear everything down             | `kind-local db-backup`, then `kind-local down`                                                                                                           |

Pausing: restarting Docker Desktop keeps the cluster; the kind nodes are
containers that come back automatically.

## Configuration model

- **`bff-customer`**: env comes from Secret `bff-customer-env` (your local
  `apps/bff-customer/.env`), then Secret `bff-customer-db` (`DATABASE_URL`), then
  ConfigMap `bff-customer-config` (`CORS_ORIGINS`, `WEB_APP_URL`, `LOG_FORMAT`,
  `SERVICE_NAME`). Later sources win. Edit the ConfigMap in
  `infra/k8s/local/manifests/bff-customer.yaml`.
- **`bff-internal`**: ConfigMap `bff-internal-config` (`ENVIRONMENT=local`).
- **Web apps**: no runtime config. `VITE_*` values are compiled into the JS at
  **image build time**, so changing an API URL or Okta client ID means rebuilding
  (`kind-local redeploy web-customer`).
- **Okta**: set `VITE_AUTH_PROVIDER=okta` (the default when unset) and, on the API,
  `OIDC_ISSUER`, `OIDC_JWKS_URL`, `OIDC_AUDIENCE` in `apps/bff-customer/.env`.
  See `apps/bff-customer/.env.local`.
- **Database**: Secret `postgres-credentials` (user/db `mckesson`, random password
  generated by `kind-local secrets` and reused on re-runs because the volume was
  initialised with it). `bff-customer-db` is listed after `bff-customer-env`, so it
  **overrides the `DATABASE_URL` in your local `.env`** (which still points at your
  machine's Postgres for `pnpm dev`). No `.env` edits needed.
- A pod that needs something on your host machine uses `host.docker.internal`,
  not `localhost`.

### Copying user links from your old local Postgres (optional)

Instead of re-linking users with `link_user.py`, copy the rows after the schema
exists (replace the connection details). Run the second command from `kind-local shell`
(the file is under `/repo`):

```bash
pg_dump --data-only --table=customer_users --column-inserts -h localhost -U <local_user> <local_db> > infra/k8s/local/.backups/users.sql
# then, inside `kind-local shell`:
kubectl -n mckesson exec -i postgres-0 -- sh -c 'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB"' < /repo/infra/k8s/local/.backups/users.sql
```

## Adding a new service

1. Create the service with a `Dockerfile` (copy `services/example-service/Dockerfile`).
2. Copy `infra/k8s/local/manifests/example-service.yaml`; change names, image, ports, and pick
   a free NodePort (30000-32767).
3. Add it to `infra/k8s/local/manifests/kustomization.yaml`.
4. If your machine needs to reach it, add a mapping in `infra/k8s/local/kind-config.yaml`
   (**requires recreating the cluster**: back up, `kind-local down`, `kind-local up`, restore;
   kind cannot change port mappings on a live cluster). Services only called by
   other pods should be `type: ClusterIP`, addressed as
   `http://<name>.mckesson.svc.cluster.local:<port>`.
5. Add it to the `SERVICES`, `KIND`, `DIR`, ... tables at the top of
   `infra/k8s/local/toolbox/local-cluster.sh` (and to the `kind-config.yaml` header comment).
6. If it has its own database (as the `services/example-service` blueprint does), follow the
   example-service pattern in `local-cluster.sh`:
   - a `<name>-db` Secret with its `DATABASE_URL` in `cmd_secrets`;
   - a `CREATE DATABASE` step plus `run_migrate_job <name>-migrate` in `cmd_migrate`;
   - a copy of `jobs/example-service-migrate.yaml`;
   - `envFrom` that Secret in the manifest, with readiness on `/health` and liveness on `/livez`.

## Troubleshooting

| Symptom                                                        | Cause / fix                                                                                                                                                                                                 |
| -------------------------------------------------------------- | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `Cannot reach Docker`                                          | Start Docker Desktop and wait for "running". Windows: Linux containers + WSL2.                                                                                                                              |
| `infra/k8s/local/kind-local: permission denied`                | `chmod +x infra/k8s/local/kind-local`, or run `sh infra/k8s/local/kind-local up`.                                                                                                                           |
| Script errors with `\r: command not found`                     | Shouldn't happen (`.gitattributes` + CRLF stripping); if it does, `git add --renormalize .` and re-checkout.                                                                                                |
| Toolbox build fails with `sha256sum: ... FAILED`               | The downloaded kind/kubectl does not match the checksum published with the release (corrupt download or a proxy rewriting files). Retry; if it persists, don't bypass the check - ask IT / check the proxy. |
| Toolbox build fails downloading kind/kubectl                   | Network/proxy blocks `kind.sigs.k8s.io` or `dl.k8s.io`. Retry on another network or ask IT.                                                                                                                 |
| Socket/permission error on `/var/run/docker.sock`              | Docker Desktop must allow the default socket; managed machines may block it (ask IT).                                                                                                                       |
| `kubectl` says `localhost:8080 ... connection refused`         | You ran your own kubectl. Use `kind-local kubectl ...`, or run `kind-local kubeconfig` and set `KUBECONFIG` (see "Using your own kubectl").                                                                 |
| `kind create` fails: "port is already allocated"               | Something uses 5173/5174/8000-8002/5433. Stop `pnpm dev` / uvicorn / the other process.                                                                                                                     |
| Pod `ErrImagePull` / `ImagePullBackOff`                        | Image not loaded into kind: `kind-local load` (tag `:local` is never pulled).                                                                                                                               |
| Pod `CreateContainerConfigError` (bff-customer)                | Secret missing: `kind-local secrets` (needs `apps/bff-customer/.env`).                                                                                                                                      |
| Migrate Job fails / `postgres` pod `Pending`                   | `kubectl -n mckesson describe pod postgres-0`; `kubectl -n mckesson logs job/db-migrate --all-containers`.                                                                                                  |
| Migrate Job loops on `postgres:5432 - no attempt`              | Init container ran as a uid with no user in the postgres image. Fixed in `db-migrate.yaml` and `bff-customer-seed.yaml` (they run it as uid 70); `git pull`, then `kind-local migrate`.                     |
| `password authentication failed`                               | Volume was created with a different password than the Secret. Wipe the DB (Day-to-day), then `kind-local secrets` + `kind-local deploy`.                                                                    |
| `Secret db-migrate not found`, or the Job shows `ErrImagePull` | `kind-local secrets`; `kind-local build db-migrate` and `kind-local load db-migrate`; then `kind-local migrate`.                                                                                            |
| `postgres:16-alpine` `ImagePullBackOff`                        | Nodes need Docker Hub access, or `docker pull postgres:16-alpine` then `kind-local shell` and `kind load docker-image postgres:16-alpine --name mckesson`.                                                  |
| Pod `CrashLoopBackOff`                                         | `kubectl -n mckesson logs <pod> --previous`. For bff-customer usually bad/missing env values.                                                                                                               |
| Code change not visible                                        | `kind-local redeploy <svc>` (the `:local` tag is reused, so a restart is required).                                                                                                                         |
| Okta `redirect_uri` mismatch                                   | Open the app as `http://localhost:5173` / `:5174` exactly (not 127.0.0.1).                                                                                                                                  |
| Browser CORS error calling the API                             | Origin must be in `CORS_ORIGINS` (ConfigMap); open the web app on `localhost`.                                                                                                                              |
| Web app calls the wrong API URL                                | `VITE_API_BASE_URL` is baked in at build: `kind-local redeploy <web svc>`.                                                                                                                                  |
| `kind-local db-backup` says postgres-0 not found               | Cluster not deployed yet: `kind-local status`, `kind-local deploy`.                                                                                                                                         |
| Builds are slow / run out of memory                            | Increase Docker Desktop CPU/RAM.                                                                                                                                                                            |

## Known limitations

- **In-memory state in `bff-customer`.** Onboarding sessions/drafts/uploads are
  Python dicts (see `CLAUDE.md`, "Scope"), so with more than 1 replica a follow-up
  request can hit another pod and miss the session (intermittent 404s). That is why
  the default is 1 replica. Rate-limiter counters are per-pod too.
- **Postgres is a single pod** (no replication or failover) and its volume is tied
  to one worker node. Running several Postgres pods needs an operator such as
  CloudNativePG; plain StatefulSet replicas would be separate, unrelated databases.
  **Deleting the cluster deletes the data**; use `kind-local db-backup`.
- **Local dev only:** NodePort exposure, `:local` image tags, no TLS, no Ingress,
  secrets from a local file, Postgres published on loopback. Production uses Azure
  (see `infra/pulumi`).
- The toolbox needs access to the Docker socket, so it is only for trusted local
  machines. `mckesson/*:local` images are built locally and never pushed.

## Without the toolbox (optional)

If you prefer your own `kind`/`kubectl` (`winget install Kubernetes.kind Kubernetes.kubectl`
or `brew install kind kubectl`), every step is plain commands. The authoritative
list is `infra/k8s/local/toolbox/local-cluster.sh`; in short:

```bash
kind create cluster --config infra/k8s/local/kind-config.yaml
docker build -f infra/docker/web.Dockerfile -t mckesson/web-customer:local \
  --build-arg APP=web-customer --build-arg VITE_API_BASE_URL=http://localhost:8000 \
  --build-arg VITE_AUTH_PROVIDER=okta --build-arg VITE_OKTA_ISSUER=<issuer> \
  --build-arg VITE_OKTA_CLIENT_ID=<client id> .          # same for web-internal (API http://localhost:8001)
docker build -f apps/bff-customer/Dockerfile -t mckesson/bff-customer:local .
docker build -t mckesson/db-migrate:local packages/python/db-migrations   # Alembic + migrations + models only
docker build -t mckesson/bff-internal:local    apps/bff-internal
docker build -t mckesson/example-service:local services/example-service
for i in web-customer web-internal bff-customer bff-internal example-service db-migrate; do
  kind load docker-image mckesson/$i:local --name mckesson; done

kubectl apply -f infra/k8s/local/manifests/namespace.yaml
kubectl -n mckesson create secret generic bff-customer-env --from-env-file=apps/bff-customer/.env --dry-run=client -o yaml | kubectl apply -f -
PGPASS=ChangeMe123   # letters/digits only
kubectl -n mckesson create secret generic postgres-credentials --from-literal=POSTGRES_USER=mckesson \
  --from-literal=POSTGRES_PASSWORD=$PGPASS --from-literal=POSTGRES_DB=mckesson --dry-run=client -o yaml | kubectl apply -f -
kubectl -n mckesson create secret generic bff-customer-db \
  --from-literal=DATABASE_URL=postgresql://mckesson:$PGPASS@postgres.mckesson.svc.cluster.local:5432/mckesson --dry-run=client -o yaml | kubectl apply -f -
kubectl -n mckesson create secret generic db-migrate \
  --from-literal=DATABASE_URL=postgresql://mckesson:$PGPASS@postgres.mckesson.svc.cluster.local:5432/mckesson --dry-run=client -o yaml | kubectl apply -f -

kubectl apply -k infra/k8s/local/manifests
kubectl -n mckesson rollout status statefulset/postgres
kubectl -n mckesson delete job db-migrate bff-customer-seed --ignore-not-found
kubectl apply -f infra/k8s/local/jobs/db-migrate.yaml
kubectl -n mckesson wait --for=condition=complete job/db-migrate --timeout=300s
kubectl apply -f infra/k8s/local/jobs/bff-customer-seed.yaml     # needs the schema, so after db-migrate
kubectl -n mckesson wait --for=condition=complete job/bff-customer-seed --timeout=300s

# manual backup / restore
kubectl -n mckesson exec postgres-0 -- sh -c 'pg_dump -U "$POSTGRES_USER" -d "$POSTGRES_DB" --clean --if-exists --no-owner --no-acl' | gzip > backup.sql.gz
gzip -dc backup.sql.gz | kubectl -n mckesson exec -i postgres-0 -- sh -c 'psql -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d "$POSTGRES_DB"'
```
