#!/usr/bin/env bash
# Stops the workflow-worker dev server (every process of it). The same as dev-stop.ps1.
# uvicorn runs as several processes, so this stops every one whose command line runs this app
# (app.main:create_app) on the port (8004 unless PORT is set) and then checks that the port is free.
# A worker on another port, and other programs, are left alone.
# Run it before dev-start.sh whenever the code has changed: an old instance keeps its old code.
set -uo pipefail

PORT="${PORT:-8004}"

if ! command -v pgrep >/dev/null 2>&1; then
  echo "pgrep was not found (Git Bash on Windows has none). On Windows use scripts/dev-stop.ps1." >&2
  exit 1
fi

pattern="app\.main:create_app.*--port $PORT"
pids="$(pgrep -f "$pattern" || true)"
if [ -z "$pids" ]; then
  echo "No workflow-worker process is running."
else
  for pid in $pids; do
    echo "Stopping process $pid"
    kill "$pid" 2>/dev/null || true
  done
  sleep 2
  for pid in $(pgrep -f "$pattern" || true); do kill -9 "$pid" 2>/dev/null || true; done
  sleep 1
fi

still=1
if command -v lsof >/dev/null 2>&1; then lsof -iTCP:"$PORT" -sTCP:LISTEN -t >/dev/null 2>&1 && still=0
elif command -v ss >/dev/null 2>&1; then ss -ltn "sport = :$PORT" 2>/dev/null | grep -q LISTEN && still=0
else (echo >"/dev/tcp/127.0.0.1/$PORT") >/dev/null 2>&1 && still=0
fi
if [ "$still" -eq 0 ]; then
  echo "Port $PORT is still in use. It is not the workflow-worker, or it did not stop." >&2
  exit 1
fi
echo "Port $PORT is free."
