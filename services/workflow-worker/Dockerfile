# syntax=docker/dockerfile:1.7

# The workflow worker: runs the workflow controller for each onboarding and sends the actions it decides on.
# Internal-only (never exposed to a browser). It does NOT run migrations: the db-migrate image owns the schema.
#
# Build context is the repo root, because the service uses the shared mckesson_db and wf_engine packages:
#   docker build -f services/workflow-worker/Dockerfile -t mckesson/workflow-worker:local .
#   docker run --rm -p 8004:8004 -e DATABASE_URL=postgresql://user:pass@host:5432/db \
#     -e WORKFLOW_WORKER_TOKEN=<24+ chars> mckesson/workflow-worker:local
FROM python:3.11-slim AS builder

ENV POETRY_VERSION=2.3.4 \
    POETRY_VIRTUALENVS_IN_PROJECT=true \
    POETRY_NO_INTERACTION=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

RUN pip install "poetry==${POETRY_VERSION}"

# Same paths as in the repo, and the same in both stages: the service's pyproject points at
# ../../packages/python/db-migrations and ../../packages/python/workflow-engine, and the venv's
# editable installs and shebangs must stay valid after the COPY.
WORKDIR /srv/packages/python/db-migrations
COPY packages/python/db-migrations/pyproject.toml packages/python/db-migrations/README.md ./
COPY packages/python/db-migrations/src ./src

WORKDIR /srv/packages/python/workflow-engine
COPY packages/python/workflow-engine/pyproject.toml packages/python/workflow-engine/README.md ./
COPY packages/python/workflow-engine/src ./src

WORKDIR /srv/services/workflow-worker
COPY services/workflow-worker/pyproject.toml services/workflow-worker/poetry.lock ./
RUN poetry install --only main --no-root --no-ansi
# onboard_logging (packages/python/logging) is not installed; it is put on the path. Copied here so the
# check below can import it the same way the runtime does.
COPY packages/python/logging/src /srv/packages/python/logging/src
# Fail the build, not the container start, if an editable install of a shared package drifts.
RUN PYTHONPATH=/srv/packages/python/logging/src .venv/bin/python -c "import mckesson_db, wf_engine, onboard_logging"


FROM python:3.11-slim AS runtime

# onboard_logging (packages/python/logging) is not installed as a package; it is put on the path.
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONPATH=/srv/packages/python/logging/src \
    PATH="/srv/services/workflow-worker/.venv/bin:$PATH"

RUN groupadd --system --gid 1001 onboard \
 && useradd --system --uid 1001 --gid onboard --no-create-home --home-dir /nonexistent --shell /usr/sbin/nologin onboard

WORKDIR /srv/services/workflow-worker
COPY --from=builder --chown=onboard:onboard /srv/services/workflow-worker/.venv ./.venv
# The editable installs of mckesson_db and wf_engine point here.
COPY --from=builder --chown=onboard:onboard /srv/packages/python/db-migrations/src /srv/packages/python/db-migrations/src
COPY --from=builder --chown=onboard:onboard /srv/packages/python/workflow-engine/src /srv/packages/python/workflow-engine/src
COPY --chown=onboard:onboard packages/python/logging/src /srv/packages/python/logging/src
COPY --chown=onboard:onboard services/workflow-worker/src ./src

USER onboard
EXPOSE 8004

# Liveness only. Readiness (database reachable) is GET /ready.
HEALTHCHECK --interval=30s --timeout=3s --start-period=10s CMD \
    python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8004/health', timeout=2)"

CMD ["uvicorn", "--factory", "app.main:create_app", "--host", "0.0.0.0", "--port", "8004", "--app-dir", "src", "--no-access-log"]
