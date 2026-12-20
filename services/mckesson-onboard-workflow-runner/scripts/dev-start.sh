#!/usr/bin/env bash
# Starts the workflow-runner for development, on port 8004, in the background (macOS, Linux, Git Bash).
# The same as dev-start.ps1. Always the same port, so dev-stop.sh can stop it every time.
#
#   export DATABASE_URL='postgresql://<user>:<password>@localhost:5432/<database>'   # never put it in a file
#   ./scripts/dev-start.sh            # --no-consumer / --no-executor leave that part off
#
# Settings it applies, unless you set them first: WORKFLOW_RUNNER_TOKEN (a local dev token), WORKER_CONSOLE_API=true,
# WORKER_CONSUMER_ENABLED=true, WORKER_EXECUTOR_ENABLED=true, WORKER_ADAPTERS=manual, WORKER_RULES=mock.
# The output goes to logs/worker-dev.log in the repository (git-ignored; worker-dev-<port>.log on another port). It waits until /ready answers.
set -euo pipefail

PORT="${PORT:-8004}"
WAIT_SECONDS="${WAIT_SECONDS:-40}"
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"   # services/mckesson-onboard-workflow-runner
REPO="$(cd "$ROOT/../.." && pwd)"

CONSUMER=true
EXECUTOR=true
for arg in "$@"; do
  case "$arg" in
    --no-consumer) CONSUMER=false ;;
    --no-executor) EXECUTOR=false ;;
    *) echo "unknown option: $arg" >&2; exit 2 ;;
  esac
done

if [ -z "${DATABASE_URL:-}" ]; then
  echo "DATABASE_URL is not set. Example: export DATABASE_URL='postgresql://user:password@localhost:5432/database'" >&2
  exit 1
fi

port_in_use() {
  if command -v lsof >/dev/null 2>&1; then lsof -iTCP:"$PORT" -sTCP:LISTEN -t >/dev/null 2>&1
  elif command -v ss >/dev/null 2>&1; then ss -ltn "sport = :$PORT" 2>/dev/null | grep -q LISTEN
  else (echo >"/dev/tcp/127.0.0.1/$PORT") >/dev/null 2>&1
  fi
}

# a worker that was just stopped can still hold the port for a moment
for _ in $(seq 1 10); do port_in_use || break; sleep 1; done
if port_in_use; then
  echo "Port $PORT is already in use. Run scripts/dev-stop.sh first." >&2
  exit 1
fi

export WORKFLOW_RUNNER_TOKEN="${WORKFLOW_RUNNER_TOKEN:-dev-token-0123456789-abcdefgh}"
# One key per calling service: the staff BFF's is WORKFLOW_RUNNER_TOKEN, the system callers' a dev key.
export WORKFLOW_RUNNER_TOKENS="${WORKFLOW_RUNNER_TOKENS:-{\"bff-internal\": \"$WORKFLOW_RUNNER_TOKEN\", \"event-source\": \"dev-event-source-0123456789-abcd\"}}"
export WORKER_CONSOLE_API="${WORKER_CONSOLE_API:-true}"
export ENVIRONMENT="${ENVIRONMENT:-local}"  # the Runner is refused anywhere else
# The runner reads no onboard.* or config.* table: it needs the user-service (8003) and the
# configurator-service (8010) running, with these keys in their token lists (local dev keys only).
export USER_SERVICE_URL="${USER_SERVICE_URL:-http://localhost:8003}"
export USER_SERVICE_TOKEN="${USER_SERVICE_TOKEN:-dev-runner-user-service-0123456789}"
export CONFIGURATOR_SERVICE_URL="${CONFIGURATOR_SERVICE_URL:-http://localhost:8010}"
export CONFIGURATOR_SERVICE_TOKEN="${CONFIGURATOR_SERVICE_TOKEN:-dev-runner-configurator-0123456789}"
export WORKER_CONSUMER_ENABLED="${WORKER_CONSUMER_ENABLED:-$CONSUMER}"
[ "$CONSUMER" = false ] && export WORKER_CONSUMER_ENABLED=false
export WORKER_EXECUTOR_ENABLED="${WORKER_EXECUTOR_ENABLED:-$EXECUTOR}"
[ "$EXECUTOR" = false ] && export WORKER_EXECUTOR_ENABLED=false
export WORKER_ADAPTERS="${WORKER_ADAPTERS:-manual}"
export WORKER_RULES="${WORKER_RULES:-mock}"

mkdir -p "$REPO/logs"
SUFFIX=""; [ "$PORT" != "8004" ] && SUFFIX="-$PORT"   # a worker on another port keeps its own log
OUT="$REPO/logs/worker-dev$SUFFIX.log"
ERR="$REPO/logs/worker-dev$SUFFIX.err.log"

cd "$ROOT"
nohup poetry run uvicorn app.main:create_app --factory --app-dir src --port "$PORT" >"$OUT" 2>"$ERR" &
disown || true

ready=false
for _ in $(seq 1 "$WAIT_SECONDS"); do
  sleep 1
  if curl -fsS "http://localhost:$PORT/ready" >/dev/null 2>&1; then ready=true; break; fi
done
if [ "$ready" != true ]; then
  echo "The worker did not answer /ready within $WAIT_SECONDS seconds. Last lines of the log:" >&2
  tail -n 15 "$ERR" >&2 || true
  exit 1
fi

DB_NAME="${DATABASE_URL##*/}"; DB_NAME="${DB_NAME%%\?*}"
echo "workflow-runner is running on port $PORT (database: $DB_NAME)"
echo "  consumer : $WORKER_CONSUMER_ENABLED"
echo "  executor : $WORKER_EXECUTOR_ENABLED (adapters: $WORKER_ADAPTERS, rules: $WORKER_RULES)"
echo "  console  : web-internal /internal/admin/console (needs bff-internal with WF_RUNNER_UI=true; the runner serves no page)"
echo "  api      : http://localhost:$PORT (X-Service-Token: $WORKFLOW_RUNNER_TOKEN)"
echo "  log      : $OUT"
echo "Stop it with scripts/dev-stop.sh"
