#!/usr/bin/env bash
# Local multi-node Kubernetes (kind) helper.
#
# Runs INSIDE the toolbox container (infra/k8s/local/toolbox/Dockerfile); use the
# wrappers in infra/k8s/local/ instead of calling this directly:
#     ./infra/k8s/local/kind-local <command>      (macOS / Linux)
#     infra\k8s\local\kind-local <command>       (Windows, kind-local.cmd)
#
# Every step is a thin wrapper over plain docker / kind / kubectl commands, all
# spelled out in infra/k8s/local/README.md ("Without the toolbox").
set -Eeuo pipefail

ROOT=/repo
CLUSTER=mckesson
NS=mckesson
TAG=local
BACKUP_DIR="$ROOT/infra/k8s/local/.backups/postgres"
# Separate database for services/example-service on the same Postgres server.
# db-backup / db-restore cover only $POSTGRES_DB (mckesson), not this one.
EXAMPLE_SERVICE_DB=example_service
# Throw-away kubeconfig, regenerated on every run (never touches your host's ~/.kube).
export KUBECONFIG=/tmp/kubeconfig

# --- Add new services here --------------------------------------------------
# KIND: web = Vite SPA (shared infra/docker/web.Dockerfile, context = repo root)
#       api = Python service with its own Dockerfile
SERVICES=(web-customer web-internal bff-customer bff-internal)
declare -A KIND=(
  [web-customer]=web [web-internal]=web
  [bff-customer]=api [bff-internal]=api
)
declare -A DIR=(
  [web-customer]=apps/web-customer [web-internal]=apps/web-internal
  [bff-customer]=apps/bff-customer [bff-internal]=apps/bff-internal
)
declare -A API_URL=( [web-customer]=http://localhost:8000 [web-internal]=http://localhost:8001 )
declare -A DOCKERFILE=(
  [bff-customer]=apps/bff-customer/Dockerfile
  [bff-internal]=apps/bff-internal/Dockerfile
)
declare -A CONTEXT=(                      # docker build context, relative to repo root
  [bff-customer]=. [bff-internal]=.
)
# Job images are built and loaded like the services but run as Jobs, not Deployments. db-migrate
# holds Alembic, the migrations and the models only: no service code, no service image.
JOB_IMAGES=(db-migrate)
declare -A JOB_DOCKERFILE=( [db-migrate]=packages/python/db-migrations/Dockerfile )
declare -A JOB_CONTEXT=( [db-migrate]=packages/python/db-migrations )   # relative to repo root
# ----------------------------------------------------------------------------

info() { printf '\033[36m%s\033[0m\n' "$*" >&2; }
warn() { printf '\033[33m%s\033[0m\n' "$*" >&2; }
die()  { printf '\033[31mERROR: %s\033[0m\n' "$*" >&2; exit 1; }
run()  { printf '\033[90m> %s\033[0m\n' "$*" >&2; "$@"; }

YES=0
CONNECTED=0

confirm() {
  [[ $YES == 1 ]] && return 0
  [[ -t 0 ]] || die "Non-interactive shell: re-run with --yes to confirm."
  local ans
  read -r -p "$1 [y/N] " ans
  [[ $ans == [yY]* ]] || die "Aborted."
}

preflight() {
  [[ -f $ROOT/infra/k8s/local/kind-config.yaml ]] \
    || die "Repository is not mounted at /repo. Run through the infra/k8s/local/kind-local (or kind-local.cmd) wrapper."
  docker info >/dev/null 2>&1 \
    || die "Cannot reach Docker. Start Docker Desktop and wait until it says 'running'."
}

cluster_exists() { kind get clusters 2>/dev/null | grep -qx "$CLUSTER"; }

connect_cluster() {
  [[ $CONNECTED == 1 ]] && return 0
  cluster_exists || die "Cluster '$CLUSTER' does not exist. Create it with: kind-local up"
  # Join the 'kind' Docker network so the API server's internal address is reachable.
  docker network connect kind "$(hostname)" >/dev/null 2>&1 || true
  kind get kubeconfig --internal --name "$CLUSTER" > "$KUBECONFIG"
  chmod 600 "$KUBECONFIG"
  kubectl config use-context "kind-$CLUSTER" >/dev/null
  CONNECTED=1
}

# Fills SEL with the service named by $1, or all services.
pick_services() {
  SEL=()
  if [[ -n ${1:-} ]]; then
    local s found=0
    for s in "${SERVICES[@]}"; do [[ $s == "$1" ]] && found=1; done
    [[ $found == 1 ]] || die "Unknown service '$1'. Choose from: ${SERVICES[*]}"
    SEL=("$1")
  else
    SEL=("${SERVICES[@]}")
  fi
}

# Fills IMAGES with the image named by $1 (a service or a job image), or with all of them.
pick_images() {
  IMAGES=()
  if [[ -n ${1:-} ]]; then
    local s found=0
    for s in "${SERVICES[@]}" "${JOB_IMAGES[@]}"; do [[ $s == "$1" ]] && found=1; done
    [[ $found == 1 ]] || die "Unknown image '$1'. Choose from: ${SERVICES[*]} ${JOB_IMAGES[*]}"
    IMAGES=("$1")
  else
    IMAGES=("${SERVICES[@]}" "${JOB_IMAGES[@]}")
  fi
}

# env_get <file> <KEY>: value of KEY from a .env file (CR/quotes stripped), empty if absent.
env_get() {
  [[ -f $1 ]] || return 0
  { grep -E "^[[:space:]]*$2[[:space:]]*=" "$1" || true; } | tail -n1 \
    | sed -E "s/^[^=]*=[[:space:]]*//; s/[[:space:]]+\$//; s/^['\"]//; s/['\"]\$//" | tr -d '\r'
}

# env_get, or a default when the key is unset or empty.
env_or() {
  local value
  value=$(env_get "$1" "$2")
  printf '%s' "${value:-$3}"
}

# ---------------------------------------------------------------- commands --

cmd_cluster() {
  if cluster_exists; then
    warn "kind cluster '$CLUSTER' already exists - skipping create."
    if ! docker port "$CLUSTER-control-plane" 2>/dev/null | grep -q '30543/tcp'; then
      warn "This cluster predates the Postgres host port (localhost:5433). To get it:"
      warn "  kind-local db-backup && kind-local down && kind-local up    (then kind-local db-restore)"
    fi
  else
    run kind create cluster --config "$ROOT/infra/k8s/local/kind-config.yaml"
  fi
  connect_cluster
  run kubectl get nodes
}

cmd_build() {
  pick_images "${1:-}"
  local s image envfile provider
  for s in "${IMAGES[@]}"; do
    image="mckesson/$s:$TAG"
    info "=== Building $image ==="
    if [[ -n ${JOB_DOCKERFILE[$s]:-} ]]; then
      (cd "$ROOT" && run docker build -f "${JOB_DOCKERFILE[$s]}" -t "$image" "${JOB_CONTEXT[$s]}")
    elif [[ ${KIND[$s]} == web ]]; then
      # Vite bakes VITE_* in at build time. Values come from the app's local .env
      # (non-secret: Okta issuer + client ID), falling back to .env.local.
      envfile="$ROOT/${DIR[$s]}/.env"
      [[ -f $envfile ]] || envfile="$ROOT/${DIR[$s]}/.env.local"
      provider=$(env_get "$envfile" VITE_AUTH_PROVIDER)
      (cd "$ROOT" && run docker build -f infra/docker/web.Dockerfile \
        --build-arg "APP=$s" \
        --build-arg "VITE_API_BASE_URL=${API_URL[$s]}" \
        --build-arg "VITE_AUTH_PROVIDER=${provider:-okta}" \
        --build-arg "VITE_OKTA_ISSUER=$(env_get "$envfile" VITE_OKTA_ISSUER)" \
        --build-arg "VITE_OKTA_CLIENT_ID=$(env_get "$envfile" VITE_OKTA_CLIENT_ID)" \
        --build-arg "VITE_CUSTOMER_APP_URL=$(env_or "$envfile" VITE_CUSTOMER_APP_URL http://localhost:5173)" \
        --build-arg "VITE_STAFF_APP_URL=$(env_or "$envfile" VITE_STAFF_APP_URL http://localhost:5174)" \
        -t "$image" .)
    else
      (cd "$ROOT" && run docker build -f "${DOCKERFILE[$s]}" -t "$image" "${CONTEXT[$s]}")
    fi
  done
}

cmd_load() {
  pick_images "${1:-}"
  connect_cluster
  local s
  for s in "${IMAGES[@]}"; do
    run kind load docker-image "mckesson/$s:$TAG" --name "$CLUSTER"
  done
}

apply_secret() { # apply_secret <name> <kubectl create secret args...>  (values are not echoed)
  local name=$1; shift
  kubectl -n "$NS" create secret generic "$name" "$@" --dry-run=client -o yaml | kubectl apply -f - >/dev/null
  info "secret/$name applied"
}

cmd_secrets() {
  connect_cluster
  local envfile="$ROOT/apps/bff-customer/.env"
  [[ -f $envfile ]] || die "apps/bff-customer/.env not found. Copy apps/bff-customer/.env.local to .env and fill it in first."
  run kubectl apply -f "$ROOT/infra/k8s/local/manifests/namespace.yaml"

  # .env may have Windows CRLF endings; strip them or values end up with a stray \r.
  local tmp; tmp=$(mktemp)
  tr -d '\r' < "$envfile" > "$tmp"
  apply_secret bff-customer-env --from-env-file="$tmp"
  rm -f "$tmp"

  # --- PostgreSQL credentials ---
  # Keep the existing password if the secret is already there: the database volume
  # was initialised with it, so a new random one would lock you out.
  local user=mckesson db=mckesson pass
  pass=$(kubectl -n "$NS" get secret postgres-credentials -o 'jsonpath={.data.POSTGRES_PASSWORD}' 2>/dev/null | base64 -d 2>/dev/null || true)
  if [[ -z $pass ]]; then
    # Alphanumeric only, so it can sit in DATABASE_URL unescaped.
    pass=$(LC_ALL=C tr -dc 'A-Za-z0-9' < /dev/urandom | head -c 24 || true)
    warn "Generated a new random Postgres password (stored only in the cluster Secret)."
  fi
  apply_secret postgres-credentials \
    --from-literal=POSTGRES_USER="$user" --from-literal=POSTGRES_PASSWORD="$pass" --from-literal=POSTGRES_DB="$db"
  local db_url="postgresql://$user:$pass@postgres.$NS.svc.cluster.local:5432/$db"
  # Overrides any localhost DATABASE_URL from your .env (bff-customer-db is listed after it).
<<<<<<< HEAD
  apply_secret bff-customer-db \
    --from-literal=DATABASE_URL="postgresql://$user:$pass@postgres.$NS.svc.cluster.local:5432/$db"
  # example-service owns a separate database on the same server (see cmd_migrate):
  # sharing `mckesson` would make both services' Alembic share one alembic_version table.
  apply_secret example-service-db \
    --from-literal=DATABASE_URL="postgresql://$user:$pass@postgres.$NS.svc.cluster.local:5432/$EXAMPLE_SERVICE_DB"
}

run_migrate_job() { # run_migrate_job <job-name>  (Job spec is immutable: delete, re-create, wait)
  local job=$1
  run kubectl -n "$NS" delete job "$job" --ignore-not-found
  run kubectl apply -f "$ROOT/infra/k8s/local/jobs/$job.yaml"
  if ! kubectl -n "$NS" wait --for=condition=complete "job/$job" --timeout=300s; then
    kubectl -n "$NS" logs "job/$job" --all-containers --tail=50 || true
    die "Migration $job failed - see logs above."
  fi
  kubectl -n "$NS" logs "job/$job" --tail=20
=======
  apply_secret bff-customer-db --from-literal=DATABASE_URL="$db_url"
  # The migration Job has a Secret of its own, so it does not depend on any service's.
  apply_secret db-migrate --from-literal=DATABASE_URL="$db_url"
}

# run_job <name> <manifest>: re-create the Job (its spec is immutable), wait for it, show its log.
run_job() {
  local name=$1 manifest=$2
  run kubectl -n "$NS" delete job "$name" --ignore-not-found
  run kubectl apply -f "$manifest"
  if ! kubectl -n "$NS" wait --for=condition=complete "job/$name" --timeout=300s; then
    kubectl -n "$NS" logs "job/$name" --all-containers --tail=50 || true
    die "Job $name failed - see logs above."
  fi
  kubectl -n "$NS" logs "job/$name" --tail=20
>>>>>>> wf-engine/impl
}

cmd_migrate() {
  connect_cluster
  # Two steps, in this order: the schema (the db-migrate image, no service code involved), then the
  # demo customers (the bff-customer image, which owns that data).
  run kubectl -n "$NS" rollout status statefulset/postgres --timeout=240s
<<<<<<< HEAD
  run_migrate_job bff-customer-migrate

  # example-service: create its database if missing (idempotent; also re-creates it
  # after the Postgres volume is wiped), then apply its Alembic migrations.
  run kubectl -n "$NS" exec postgres-0 -- sh -c \
    "psql -U \"\$POSTGRES_USER\" -d \"\$POSTGRES_DB\" -tAc \"SELECT 1 FROM pg_database WHERE datname = '$EXAMPLE_SERVICE_DB'\" | grep -q 1 \
     || psql -v ON_ERROR_STOP=1 -U \"\$POSTGRES_USER\" -d \"\$POSTGRES_DB\" -c 'CREATE DATABASE $EXAMPLE_SERVICE_DB'"
  run_migrate_job example-service-migrate
=======
  kubectl -n "$NS" get secret db-migrate >/dev/null 2>&1 \
    || die "Secret db-migrate not found. Run: kind-local secrets"
  kubectl -n "$NS" delete job bff-customer-migrate --ignore-not-found >/dev/null  # replaced by the two Jobs below
  run_job db-migrate "$ROOT/infra/k8s/local/jobs/db-migrate.yaml"
  run_job bff-customer-seed "$ROOT/infra/k8s/local/jobs/bff-customer-seed.yaml"
>>>>>>> wf-engine/impl
}

cmd_status() {
  connect_cluster
  run kubectl -n "$NS" get pods -o wide
  run kubectl -n "$NS" get svc
  cat <<'EOF'

Open:
  web-customer     http://localhost:5173
  web-internal     http://localhost:5174
  bff-customer     http://127.0.0.1:8000/docs
  bff-internal     http://127.0.0.1:8001/docs
  postgres         127.0.0.1:5433   (user/db: mckesson; password: see README, "Database access")
EOF
}

cmd_deploy() {
  connect_cluster
  run kubectl apply -k "$ROOT/infra/k8s/local/manifests"
  cmd_migrate
  local s
  for s in "${SERVICES[@]}"; do
    run kubectl -n "$NS" rollout status "deployment/$s" --timeout=180s
  done
  cmd_status
}

cmd_redeploy() {
  local only=${1:-}
  # A job image has no pods to restart: rebuild and load it, then re-run its Job.
  if [[ -n $only && -n ${JOB_DOCKERFILE[$only]:-} ]]; then
    cmd_build "$only"
    cmd_load "$only"
    info "Rebuilt and loaded $only. Re-run it with: kind-local migrate"
    return 0
  fi
  # Rebuild -> load into kind -> restart pods (the :local tag is reused, so a restart is required).
  pick_services "$only"
  local s
  cmd_build "$only"
  cmd_load "$only"
  for s in "${SEL[@]}"; do
    run kubectl -n "$NS" rollout restart "deployment/$s"
    run kubectl -n "$NS" rollout status "deployment/$s" --timeout=180s
  done
}

cmd_psql() {
  connect_cluster
  local t=-i; [[ -t 0 ]] && t=-it
  kubectl -n "$NS" exec "$t" postgres-0 -- sh -c 'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB"'
}

# Prints row counts and the Okta user links currently in the database (never fails the caller).
db_summary() {
  kubectl -n "$NS" exec postgres-0 -- sh -c 'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -P pager=off \
    -c "SELECT (SELECT count(*) FROM customers) AS customers, (SELECT count(*) FROM customer_users) AS user_links;" \
    -c "SELECT c.customer_code, u.invited_email, u.role, u.status, (u.okta_sub IS NOT NULL) AS bound FROM customer_users u JOIN customers c ON c.id = u.customer_id ORDER BY 1, 2;"' \
    || warn "(could not read summary)"
}

# Number of customer_users rows inside a .sql.gz dump (rows of its COPY block).
dump_user_links() {
  gzip -dc "$1" | awk '/^COPY public\.customer_users /{f=1; next} /^\\\.$/{f=0} f{n++} END{print n+0}'
}

# Manual backup: plain SQL dump saved on YOUR machine in infra/k8s/local/.backups/postgres/ (gitignored).
cmd_db_backup() {
  connect_cluster
  kubectl -n "$NS" get pod postgres-0 >/dev/null 2>&1 || die "Pod postgres-0 not found. Is the cluster deployed? (kind-local status)"
  kubectl -n "$NS" wait --for=condition=ready pod/postgres-0 --timeout=60s >/dev/null || die "postgres-0 is not ready."
  mkdir -p "$BACKUP_DIR"
  local out="$BACKUP_DIR/mckesson-$(date +%Y%m%d-%H%M%S).sql.gz"
  info "Dumping database to infra/k8s/local/.backups/postgres/$(basename "$out") ..."
  if ! kubectl -n "$NS" exec postgres-0 -- sh -c \
      'pg_dump -U "$POSTGRES_USER" -d "$POSTGRES_DB" --clean --if-exists --no-owner --no-acl' | gzip > "$out"; then
    rm -f "$out"; die "Backup failed."
  fi
  if ! gzip -t "$out" 2>/dev/null || [[ $(stat -c %s "$out") -lt 200 ]]; then
    rm -f "$out"; die "Backup file is empty or corrupt; nothing was saved."
  fi
  info "Backup saved: infra/k8s/local/.backups/postgres/$(basename "$out") ($(du -h "$out" | cut -f1))"
  info "Database contents captured in this backup:"
  db_summary
}

# Manual restore: replaces the database contents with a dump (newest by default).
cmd_db_restore() {
  local file=${1:-}
  if [[ -z $file ]]; then
    file=$(ls -1t "$BACKUP_DIR"/*.sql.gz 2>/dev/null | head -n1 || true)
    [[ -n $file ]] || die "No backups found in infra/k8s/local/.backups/postgres/. Create one with: kind-local db-backup"
  else
    # Accept Windows-style paths (.\infra\k8s\local\.backups\postgres\x.sql.gz), a repo-relative path,
    # or just the file name.
    file=${file//\\//}
    file=${file#./}
    if [[ ! -f $file ]]; then
      if [[ -f "$BACKUP_DIR/$(basename "$file")" ]]; then
        file="$BACKUP_DIR/$(basename "$file")"
      fi
    fi
  fi
  [[ -f $file ]] || die "Backup file not found: $file (looked in the repo and in infra/k8s/local/.backups/postgres/). Use just the file name, e.g. kind-local db-restore mckesson-20261102-070248.sql.gz, or omit it for the newest. List dumps with: ls infra/k8s/local/.backups/postgres  (Windows: dir infra\\k8s\\local\\.backups\\postgres)"
  gzip -t "$file" 2>/dev/null || die "Not a valid .gz file: $file"
  connect_cluster
  kubectl -n "$NS" wait --for=condition=ready pod/postgres-0 --timeout=120s >/dev/null || die "postgres-0 is not ready."
  warn "This REPLACES all data in the cluster database with: ${file#"$ROOT"/}"
  if [[ -z ${1:-} ]]; then
    warn "(newest backup chosen automatically; pass a file name to restore a different one: ls infra/k8s/local/.backups/postgres)"
  fi
  info "This backup contains $(dump_user_links "$file") user link(s) (customer_users rows)."
  confirm "Restore now?"
  gzip -dc "$file" | kubectl -n "$NS" exec -i postgres-0 -- sh -c \
    'psql -v ON_ERROR_STOP=1 -q -U "$POSTGRES_USER" -d "$POSTGRES_DB"' >/dev/null
  info "Restore complete. Applying any newer migrations and restarting bff-customer ..."
  cmd_migrate
  info "Database contents after restore:"
  db_summary
  run kubectl -n "$NS" rollout restart deployment/bff-customer
  run kubectl -n "$NS" rollout status deployment/bff-customer --timeout=180s
}

# Write a kubeconfig that works from the HOST (127.0.0.1 API address), so a kubectl
# installed on your own machine can talk to the cluster.
cmd_kubeconfig() {
  cluster_exists || die "Cluster '$CLUSTER' does not exist. Create it with: kind-local up"
  local out="$ROOT/infra/k8s/local/.kubeconfig"
  kind get kubeconfig --name "$CLUSTER" > "$out"
  chmod 600 "$out" 2>/dev/null || true
  info "Wrote infra/k8s/local/.kubeconfig (gitignored; contains cluster credentials)."
  info "Use it from your own terminal, from the repo root:"
  info "  PowerShell:  \$env:KUBECONFIG = \"\$PWD\\infra\\k8s\\local\\.kubeconfig\""
  info "  cmd.exe:     set KUBECONFIG=%CD%\\infra\\k8s\\local\\.kubeconfig"
  info "  macOS/Linux: export KUBECONFIG=\"\$PWD/infra/k8s/local/.kubeconfig\""
  info "Then:  kubectl -n mckesson get pods -o wide"
  info "Re-run this command if you recreate the cluster (the API port changes)."
}

# Pre-register an Okta login email for a customer (runs scripts/link_user.py in a bff-customer pod).
# Usage: kind-local link-user --email <email> --customer <customer-id> [--role owner|member]
cmd_link_user() {
  [[ $# -gt 0 ]] || die "Usage: kind-local link-user --email <your-okta-login-email> --customer cust-patel-ophthalmology [--role owner|member]"
  connect_cluster
  kubectl -n "$NS" exec deploy/bff-customer -- sh -c 'cd /app && exec python scripts/link_user.py "$@"' sh "$@"
}

cmd_down() {
  warn "This deletes the kind cluster AND all Postgres data inside it."
  warn "Back up first (manual): kind-local db-backup"
  confirm "Delete cluster '$CLUSTER'?"
  run kind delete cluster --name "$CLUSTER"
}

cmd_help() {
  cat <<'EOF'
Local Kubernetes (kind) helper.  Usage: kind-local <command> [args]

Cluster
  up                      create cluster, build + load images, create secrets, deploy, migrate
  cluster                 create the 3-node kind cluster only
  build [image]           build image(s)          (web-customer web-internal bff-customer bff-internal db-migrate)
  load [image]            load image(s) into the kind nodes
  secrets                 (re)create Secrets from apps/bff-customer/.env + Postgres credentials (+ db-migrate)
  deploy                  apply manifests, run DB migration, wait for rollouts
  redeploy [svc]          rebuild + load + restart one service (or all)
  status                  show pods, services and URLs
  down [--yes]            DELETE the cluster (and its Postgres data)

Database
  migrate                 run the db-migrate Job (alembic upgrade head), then seed customers (idempotent)
  psql                    SQL shell in the Postgres pod
  link-user --email E --customer C [--role owner|member]
                          let an Okta user (by login email) access a customer
  db-backup              dump the database to infra/k8s/local/.backups/postgres/*.sql.gz   (manual)
  db-restore [file]       restore newest (or given) dump                   (manual) [--yes]

Tools
  kubectl <args...>       run kubectl against the cluster (no local install needed)
  kubeconfig              write infra/k8s/local/.kubeconfig so YOUR OWN kubectl can reach the cluster
  shell                   bash with kubectl/kind/docker, already pointed at the cluster
EOF
}

# ------------------------------------------------------------------- main --

ARGS=()
for a in "$@"; do
  case $a in
    --yes|-y) YES=1 ;;
    *) ARGS+=("$a") ;;
  esac
done
set -- "${ARGS[@]+"${ARGS[@]}"}"

cmd=${1:-help}
[[ $# -gt 0 ]] && shift

case $cmd in
  help|-h|--help) cmd_help; exit 0 ;;
esac

preflight

case $cmd in
  up)         cmd_cluster; cmd_build; cmd_load; cmd_secrets; cmd_deploy ;;
  cluster)    cmd_cluster ;;
  build)      cmd_build "${1:-}" ;;
  load)       cmd_load "${1:-}" ;;
  secrets)    cmd_secrets ;;
  deploy)     cmd_deploy ;;
  migrate)    cmd_migrate ;;
  redeploy)   cmd_redeploy "${1:-}" ;;
  status)     cmd_status ;;
  psql)       cmd_psql ;;
  link-user)  cmd_link_user "$@" ;;
  db-backup)  cmd_db_backup ;;
  db-restore) cmd_db_restore "${1:-}" ;;
  down)       cmd_down ;;
  kubeconfig) cmd_kubeconfig ;;
  kubectl)    connect_cluster; exec kubectl "$@" ;;
  shell)      connect_cluster; exec bash ;;
  *)          cmd_help; die "Unknown command '$cmd'" ;;
esac
