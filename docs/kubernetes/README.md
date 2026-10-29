# Local Kubernetes (multi-node) setup

Runs every workload in its own Deployment (2 replicas each) on a local 3-node
cluster built with [kind](https://kind.sigs.k8s.io/) (Kubernetes-in-Docker) on
top of Docker Desktop. It needs no AI tooling: everything is plain
`docker`, `kind`, and `kubectl`.

## What you get

| Workload          | Source                     | Pod port | Local URL (unchanged from `pnpm dev`) |
| ----------------- | -------------------------- | -------- | ------------------------------------- |
| `web-customer`    | `apps/web-customer`        | 8080     | http://localhost:5173                 |
| `web-internal`    | `apps/web-internal`        | 8080     | http://localhost:5174                 |
| `bff-customer`    | `apps/bff-customer`        | 8000     | http://127.0.0.1:8000/docs            |
| `bff-internal`    | `apps/bff-internal`        | 8001     | http://127.0.0.1:8001/docs            |
| `example-service` | `services/example-service` | 8002     | http://127.0.0.1:8002/docs            |

Plus **PostgreSQL 16** (`postgres`, 1 replica StatefulSet with a 2 GiB
persistent volume), reachable only inside the cluster at
`postgres.mckesson.svc.cluster.local:5432`. `bff-customer` gets its
`DATABASE_URL` from the cluster, so **your local Postgres is no longer used**
(and doesn't need to be running). From your machine use `k8s.ps1 db-forward`
(localhost:5433) or `k8s.ps1 psql`.

```
browser ──localhost:5173──▶ kind node (hostPort) ──▶ NodePort 30173 ──▶ Service web-customer ──▶ 2 pods
         (same pattern for 5174→30174, 8000→30800, 8001→30801, 8002→30802)

kind cluster "mckesson":  control-plane  |  worker-1  |  worker-2     (pods spread across the workers)
```

Because the host ports are identical to local dev, **no Okta redirect URI or
CORS changes are needed** (`http://localhost:5173/auth/callback` and
`http://localhost:5174/auth/callback` are already registered).

Files involved:

| Path                                   | Purpose                                                        |
| -------------------------------------- | -------------------------------------------------------------- |
| `infra/k8s/kind-config.yaml`           | 1 control-plane + 2 workers, host-port mappings                |
| `infra/k8s/base/*.yaml`                | Kustomize manifests (Deployment, Service, PDB, ConfigMap); `postgres.yaml` = StatefulSet + Service |
| `infra/k8s/jobs/bff-customer-migrate.yaml` | One-shot Job: `alembic upgrade head` + seed customers      |
| `infra/k8s/scripts/k8s.ps1`            | Optional PowerShell wrapper around the commands below          |
| `infra/docker/web.Dockerfile`          | Shared image build for both Vite SPAs (nginx, non-root)        |
| `apps/*/Dockerfile`, `services/*/Dockerfile` | Python service images (non-root, Poetry, uvicorn)        |

## Prerequisites

1. **Docker Desktop** running (WSL2 backend on Windows). Give it at least
   **4 CPUs / 8 GB RAM** (Settings → Resources); 3 nodes plus builds are heavy.
   Do **not** need to enable Docker Desktop's built-in Kubernetes; kind brings
   its own cluster. If it is enabled, both can coexist.
2. **kind** and **kubectl**:

   ```powershell
   # Windows
   winget install Kubernetes.kind
   winget install Kubernetes.kubectl
   ```

   ```bash
   # macOS
   brew install kind kubectl
   ```

3. Confirm: `docker info`, `kind version`, `kubectl version --client`.
4. Local env file for the customer API (holds secrets, gitignored):

   ```powershell
   Copy-Item apps/bff-customer/.env.example apps/bff-customer/.env
   # then fill in OIDC_*, ANTHROPIC_API_KEY, etc. (ask a teammate for values)
   ```

   Web apps' `.env` files (`apps/web-*/.env`, copy from `.env.example`) supply
   the Okta issuer/client ID used at image build time.

5. Free host ports: 5173, 5174, 8000, 8001, 8002. **Stop `pnpm dev` and any
   local uvicorn first**, otherwise cluster creation fails with "port is already
   allocated".

## Quick start (script)

From the repo root in PowerShell:

```powershell
./infra/k8s/scripts/k8s.ps1 up
```

This creates the cluster, builds all 5 images, loads them into the nodes,
creates the Secrets (`bff-customer-env` from `apps/bff-customer/.env`, a random
Postgres password, and the in-cluster `DATABASE_URL`), applies the manifests,
starts Postgres, runs the DB migration + seed Job, waits for rollouts, and
prints the URLs. First run takes ~5–10 minutes (image builds, `postgres:16-alpine`
pull).

Other commands: `cluster`, `build [svc]`, `load [svc]`, `secrets`, `deploy`,
`migrate`, `psql`, `db-forward`, `redeploy [svc]`, `status`, `down`. If PowerShell blocks the script:
`powershell -ExecutionPolicy Bypass -File infra/k8s/scripts/k8s.ps1 up`.

## Manual steps (what the script does)

```bash
# 1. Cluster (3 nodes)
kind create cluster --config infra/k8s/kind-config.yaml
kubectl config use-context kind-mckesson
kubectl get nodes                       # expect 3 nodes Ready

# 2. Images (run from repo root)
docker build -f infra/docker/web.Dockerfile -t mckesson/web-customer:local \
  --build-arg APP=web-customer --build-arg VITE_API_BASE_URL=http://localhost:8000 \
  --build-arg VITE_AUTH_PROVIDER=okta \
  --build-arg VITE_OKTA_ISSUER=<issuer> --build-arg VITE_OKTA_CLIENT_ID=<web-customer client id> .

docker build -f infra/docker/web.Dockerfile -t mckesson/web-internal:local \
  --build-arg APP=web-internal --build-arg VITE_API_BASE_URL=http://localhost:8001 \
  --build-arg VITE_AUTH_PROVIDER=okta \
  --build-arg VITE_OKTA_ISSUER=<issuer> --build-arg VITE_OKTA_CLIENT_ID=<web-internal client id> .

docker build -f apps/bff-customer/Dockerfile -t mckesson/bff-customer:local .   # context = repo root
docker build -t mckesson/bff-internal:local    apps/bff-internal
docker build -t mckesson/example-service:local services/example-service

# 3. Load images into every kind node (kind nodes can't see your local Docker images otherwise)
for i in web-customer web-internal bff-customer bff-internal example-service; do
  kind load docker-image mckesson/$i:local --name mckesson
done

# 4. Namespace + secrets
kubectl apply -f infra/k8s/base/namespace.yaml
kubectl -n mckesson create secret generic bff-customer-env \
  --from-env-file=apps/bff-customer/.env --dry-run=client -o yaml | kubectl apply -f -

# Postgres credentials + the DATABASE_URL bff-customer will use (pick a password; keep it URL-safe: letters/digits)
PGPASS='ChangeMe123'
kubectl -n mckesson create secret generic postgres-credentials \
  --from-literal=POSTGRES_USER=mckesson --from-literal=POSTGRES_PASSWORD=$PGPASS \
  --from-literal=POSTGRES_DB=mckesson --dry-run=client -o yaml | kubectl apply -f -
kubectl -n mckesson create secret generic bff-customer-db \
  --from-literal=DATABASE_URL=postgresql://mckesson:$PGPASS@postgres.mckesson.svc.cluster.local:5432/mckesson \
  --dry-run=client -o yaml | kubectl apply -f -

# 5. Deploy (Postgres + all services)
kubectl apply -k infra/k8s/base
kubectl -n mckesson rollout status statefulset/postgres

# 6. Create the schema and seed customers (re-run any time; idempotent)
kubectl -n mckesson delete job bff-customer-migrate --ignore-not-found
kubectl apply -f infra/k8s/jobs/bff-customer-migrate.yaml
kubectl -n mckesson wait --for=condition=complete job/bff-customer-migrate --timeout=300s
kubectl -n mckesson logs job/bff-customer-migrate

kubectl -n mckesson get pods -o wide    # 11 pods, spread over the 2 workers
```

(PowerShell: use `$PGPASS = 'ChangeMe123'`.)

## Verify

```bash
kubectl get nodes                                   # 3 Ready
kubectl -n mckesson get deploy                      # all 2/2 READY
kubectl -n mckesson get sts,pvc                     # postgres 1/1, PVC Bound
kubectl -n mckesson get job bff-customer-migrate    # COMPLETIONS 1/1
./infra/k8s/scripts/k8s.ps1 psql                    # then:  \dt   (customers, customer_users, ...)
kubectl -n mckesson get pods -o wide                # NODE column shows both workers
curl http://127.0.0.1:8000/health                   # {"status":"ok",...}
curl http://127.0.0.1:8001/health
curl http://127.0.0.1:8002/health
```

Then open the web URLs and sign in with Okta. To see load-balancing across
replicas: `kubectl -n mckesson logs -l app.kubernetes.io/name=bff-customer --prefix -f`.

## First-time data setup (once the cluster is up)

Run these once after the pods are `Running`, to prepare the in-cluster
database and give your Okta user access. They run **inside a `bff-customer`
pod**, which already has the in-cluster `DATABASE_URL`, so no local Postgres or
Python install is needed.

> `k8s.ps1 up` / `deploy` already runs steps 1 and 2 through the
> `bff-customer-migrate` Job. Run them manually only if you deployed with raw
> `kubectl` commands, or want to re-run them. Step 3 is always manual.

**1. Create the database schema.** Applies the Alembic migrations (tables such
as `customers` and `customer_users`). Safe to re-run; it only applies
migrations not yet applied.

```bash
kubectl -n mckesson exec deploy/bff-customer -- sh -c "cd /app && alembic upgrade head"
```

**2. Load the seed customers.** Loads the fixture customers and insights (for
example `cust-patel-ophthalmology`) from `customers.json` / `insights.json`.
Idempotent: re-running updates those customers and never touches user links.

```bash
kubectl -n mckesson exec deploy/bff-customer -- sh -c "cd /app && python scripts/seed_customers.py"
```

Expected output: `Seeded N customers and M insights.`

**3. Link your Okta user to a customer.** Pre-registers your login email as
`owner` of the customer, so `GET /me` returns that customer on first sign-in
(the first login binds your immutable Okta `sub` to the row). Change `--email`
for each person who needs access: replace `<your-okta-login-email>` with the
exact email you sign in with in Okta (remove the angle brackets; quote it if
your shell requires), and change `cust-patel-ophthalmology` if they belong to a
different customer. The user must also be assigned to the Okta
app in the Okta admin console. Safe to re-run.

```bash
kubectl -n mckesson exec deploy/bff-customer -- sh -c "cd /app && python scripts/link_user.py --email <your-okta-login-email> --customer cust-patel-ophthalmology --role owner"
```

`--role` is `owner` or `member` (default). Run order matters: migrate, then
seed (the customer must exist), then link.

Check the result:

```bash
./infra/k8s/scripts/k8s.ps1 psql
# then in psql:
#   SELECT id FROM customers;
#   SELECT * FROM customer_users;
```

Do not skip the `cd /app`: the Alembic config and scripts use paths relative
to `/app` in the image. If `exec` says `alembic: not found` or the script is
missing, the `bff-customer` image is stale; run `k8s.ps1 redeploy bff-customer`.

## Day-to-day

| Task                              | Command                                                                 |
| --------------------------------- | ----------------------------------------------------------------------- |
| Code changed in one service       | `./infra/k8s/scripts/k8s.ps1 redeploy bff-customer`                     |
| Same, manually                    | `docker build ...` → `kind load docker-image ...` → `kubectl -n mckesson rollout restart deploy/<name>` |
| `bff-customer/.env` changed       | `k8s.ps1 secrets` then `kubectl -n mckesson rollout restart deploy/bff-customer` |
| Change replica count              | edit `replicas:` in `infra/k8s/base/<svc>.yaml`, `kubectl apply -k infra/k8s/base` (or `kubectl -n mckesson scale deploy/<svc> --replicas=3` temporarily) |
| Re-run migrations / re-seed       | `k8s.ps1 migrate` (after rebuilding + loading `bff-customer` if you added a migration) |
| SQL shell                         | `k8s.ps1 psql`                                                          |
| Connect GUI/psql from your machine| `k8s.ps1 db-forward` → `localhost:5433`, user/db `mckesson`, password: `kubectl -n mckesson get secret postgres-credentials -o jsonpath='{.data.POSTGRES_PASSWORD}'` (base64-decode) |
| Link an Okta user to a customer   | see "First-time data setup", step 3 |
| Wipe the database only            | `kubectl -n mckesson delete sts postgres; kubectl -n mckesson delete pvc data-postgres-0; kubectl apply -k infra/k8s/base; ./infra/k8s/scripts/k8s.ps1 migrate` |
| Logs                              | `kubectl -n mckesson logs deploy/<name> -f`                             |
| Shell into a pod                  | `kubectl -n mckesson exec -it deploy/<name> -- sh` (nginx) / `bash` (python) |
| Tear everything down              | `k8s.ps1 down` (= `kind delete cluster --name mckesson`)                |

Pausing: restarting Docker Desktop keeps the cluster; `kind` nodes are
containers that come back up automatically.

## Configuration model

- **`bff-customer`**: env comes from Secret `bff-customer-env` (your local
  `apps/bff-customer/.env`), then ConfigMap `bff-customer-config`
  (`CORS_ORIGINS`, `WEB_APP_URL`, `LOG_FORMAT`, `SERVICE_NAME`), which wins on
  conflicts. Edit the ConfigMap in `infra/k8s/base/bff-customer.yaml`.
- **`bff-internal`**: ConfigMap `bff-internal-config` (`ENVIRONMENT=local`).
- **Web apps**: no runtime config. `VITE_*` values are compiled into the JS at
  **image build time**, so changing an API URL or Okta client ID means
  rebuilding the image (`k8s.ps1 redeploy web-customer`).
- **Okta**: for Okta login set `VITE_AUTH_PROVIDER=okta` (script default when
  unset) and, on the API, `ENVIRONMENT` not in `local|development|dev` or
  `MOCK_AUTH=false`, plus `OIDC_ISSUER`, `OIDC_JWKS_URL`, `OIDC_AUDIENCE` in
  `apps/bff-customer/.env`. See the comments in `apps/bff-customer/.env.example`.
- **Database**: Secret `postgres-credentials` (user/db `mckesson`, random
  password generated by `k8s.ps1 secrets`, reused on re-runs because the volume
  was initialised with it) and Secret `bff-customer-db` holding `DATABASE_URL`.
  `bff-customer-db` is listed after `bff-customer-env` in `envFrom`, so it
  **overrides the `DATABASE_URL` in your local `.env`** (which still points at
  your machine's Postgres for `pnpm dev`). No `.env` edits needed. The URL uses
  the `postgresql://` form, which the app converts to asyncpg
  (`apps/bff-customer/src/app/db/engine.py`).
- If you ever need a pod to reach something on your host machine, use
  `host.docker.internal`, not `localhost`.

### Moving existing data from your local Postgres (optional)

The new database starts with the schema and the seeded fixture customers only.
Okta user links (`customer_users`) from your local database are not carried
over. Either re-link users with `link_user.py` (see Day-to-day), or copy the
rows after `migrate` has run (replace the local connection details):

```bash
pg_dump --data-only --table=customer_users --column-inserts -h localhost -U <local_user> <local_db> > users.sql
kubectl -n mckesson exec -i statefulset/postgres -- sh -c 'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB"' < users.sql
```

Other tables are re-created by the seed (`seed_customers.py`).

### Upgrading an existing cluster (created before Postgres was added)

```powershell
./infra/k8s/scripts/k8s.ps1 redeploy bff-customer   # new image includes alembic + scripts
./infra/k8s/scripts/k8s.ps1 secrets                 # adds the postgres + DATABASE_URL secrets
./infra/k8s/scripts/k8s.ps1 deploy                  # starts Postgres, runs migrate, rolls pods
kubectl -n mckesson rollout restart deploy/bff-customer   # pick up the new DATABASE_URL
```

## Adding a new service

1. Create the service with a `Dockerfile` (copy `services/example-service/Dockerfile`).
2. Copy `infra/k8s/base/example-service.yaml`; change names, image, ports, and
   pick a free NodePort (30000–32767).
3. Add it to `infra/k8s/base/kustomization.yaml`.
4. If the host needs to reach it, add a mapping in `infra/k8s/kind-config.yaml`
   (**requires recreating the cluster**: `k8s.ps1 down` then `up`; kind cannot
   change port mappings on a live cluster). Services only called by other pods
   should be `type: ClusterIP`, addressed as
   `http://<name>.mckesson.svc.cluster.local:<port>`.
5. Add an entry to `$Services` in `infra/k8s/scripts/k8s.ps1`.

## Troubleshooting

| Symptom                                           | Cause / fix                                                                                  |
| ------------------------------------------------- | -------------------------------------------------------------------------------------------- |
| `kind create` fails: "port is already allocated"  | Something uses 5173/5174/8000-8002. Stop `pnpm dev` / uvicorn.                               |
| Pod `ErrImagePull` / `ImagePullBackOff`           | Image not loaded into kind. Run `k8s.ps1 load` (images use tag `:local`, never pulled).      |
| Pod `CreateContainerConfigError` (bff-customer)   | Secret missing. Run `k8s.ps1 secrets` (needs `apps/bff-customer/.env`).                      |
| Migrate Job fails / `postgres` pod `Pending`      | `kubectl -n mckesson describe pod postgres-0` (PVC/StorageClass), `kubectl -n mckesson logs job/bff-customer-migrate --all-containers`. |
| `password authentication failed`                  | Postgres volume was created with a different password than the Secret. Wipe the DB (see Day-to-day) and re-run `secrets` + `deploy`. |
| `alembic: not found` / no `alembic` dir in image  | `bff-customer` image is stale. `k8s.ps1 redeploy bff-customer`.                              |
| `postgres:16-alpine` `ImagePullBackOff`           | Nodes need internet access to Docker Hub. Or `docker pull postgres:16-alpine; kind load docker-image postgres:16-alpine --name mckesson`. |
| Pod `CrashLoopBackOff`                            | `kubectl -n mckesson logs <pod> --previous`. For bff-customer usually bad/missing env values.|
| Code change not visible                           | Rebuild, `kind load`, then `rollout restart` (same `:local` tag is reused).                  |
| Okta error `redirect_uri` mismatch                | Must be opened as `http://localhost:5173` / `:5174` exactly (not 127.0.0.1).                 |
| Browser CORS error calling API                    | Origin must be in `CORS_ORIGINS` (ConfigMap); web must be opened on `localhost`.             |
| Web app calls wrong API URL                       | `VITE_API_BASE_URL` is baked in at build; rebuild the image.                                 |
| Builds are slow / OOM                             | Increase Docker Desktop CPU/RAM.                                                             |
| `kubectl` talks to the wrong cluster              | `kubectl config use-context kind-mckesson`                                                   |

## Known limitations (read before relying on 2 replicas)

- **Onboarding sessions/drafts/uploads are in-memory Python dicts** in
  `bff-customer` (see `CLAUDE.md`, "Scope"). With 2 replicas a follow-up
  request can land on the other pod and not find the session. Expect
  intermittent 404s on session routes until state moves to a shared store. As a
  stopgap for demos, scale to 1: `kubectl -n mckesson scale deploy/bff-customer --replicas=1`.
  The same applies to any in-process rate limiter counters (per-pod).
- **Postgres is a single replica** (no replication/failover) and its volume is
  tied to one worker node. `k8s.ps1 down` (deleting the cluster) **deletes the
  data**; restarting Docker Desktop does not. Use `pg_dump` to keep anything
  valuable.
- This is a **local dev** environment: NodePort exposure, `:local` image tags, no
  TLS, no Ingress, secrets from a local file. Production uses Azure (see
  `infra/pulumi`).
- `mckesson/*:local` images are built on your machine and are not pushed anywhere.
