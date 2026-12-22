# syntax=docker/dockerfile:1.7

# The workflow runner: runs the workflow controller for each onboarding and sends the actions it decides on.
# Internal-only (never exposed to a browser). It does NOT run migrations: the db-migrate image owns the schema.
#
# Build context is the repo root, because the service uses the shared mckesson_db and workflow_engine packages:
#   docker build -f services/mckesson-onboard-workflow-runner/Dockerfile -t mckesson/workflow-runner:local .
#   docker run --rm -p 8004:8004 -e DATABASE_URL=postgresql://user:pass@host:5432/db \
#     -e WORKFLOW_RUNNER_TOKEN=<24+ chars> mckesson/workflow-runner:local
FROM python:3.11-slim AS builder

ENV POETRY_VERSION=2.3.4 \
    POETRY_VIRTUALENVS_IN_PROJECT=true \
    POETRY_NO_INTERACTION=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

RUN pip install "poetry==${POETRY_VERSION}"

# Same paths as in the repo, and the same in both stages: the service's pyproject points at
# ../../packages/python/mckesson-onboard-db, mckesson-onboard-workflow-engine and mckesson-onboard-authz-core, and the venv's
# editable installs and shebangs must stay valid after the COPY.
WORKDIR /srv/packages/python/mckesson-onboard-db
COPY packages/python/mckesson-onboard-db/pyproject.toml packages/python/mckesson-onboard-db/README.md ./
COPY packages/python/mckesson-onboard-db/src ./src

WORKDIR /srv/packages/python/mckesson-onboard-workflow-engine
COPY packages/python/mckesson-onboard-workflow-engine/pyproject.toml packages/python/mckesson-onboard-workflow-engine/README.md ./
COPY packages/python/mckesson-onboard-workflow-engine/src ./src

WORKDIR /srv/packages/python/mckesson-onboard-authz-core
COPY packages/python/mckesson-onboard-authz-core/pyproject.toml packages/python/mckesson-onboard-authz-core/README.md ./
COPY packages/python/mckesson-onboard-authz-core/src ./src

# The scheduled jobs (MPL-1172): the runner job activity calls onboard_jobs.runner.run_job.
WORKDIR /srv/packages/python/mckesson-onboard-jobs
COPY packages/python/mckesson-onboard-jobs/pyproject.toml packages/python/mckesson-onboard-jobs/README.md ./
COPY packages/python/mckesson-onboard-jobs/src ./src

# audit-core (the @audited decorator, MPL-1184).
WORKDIR /srv/packages/python/mckesson-onboard-audit-core
COPY packages/python/mckesson-onboard-audit-core/pyproject.toml packages/python/mckesson-onboard-audit-core/README.md ./
COPY packages/python/mckesson-onboard-audit-core/src ./src

WORKDIR /srv/packages/python/mckesson-onboard-kafka
COPY packages/python/mckesson-onboard-kafka/pyproject.toml packages/python/mckesson-onboard-kafka/README.md ./
COPY packages/python/mckesson-onboard-kafka/src ./src
WORKDIR /srv/packages/python/mckesson-onboard-3party-integration-core
COPY packages/python/mckesson-onboard-3party-integration-core/pyproject.toml ./
COPY packages/python/mckesson-onboard-3party-integration-core/src ./src

WORKDIR /srv/packages/python/blob-storage/mckesson-onboard-3party-integration-storage
COPY packages/python/blob-storage/mckesson-onboard-3party-integration-storage/pyproject.toml ./
COPY packages/python/blob-storage/mckesson-onboard-3party-integration-storage/src ./src

WORKDIR /srv/services/mckesson-onboard-workflow-runner
COPY services/mckesson-onboard-workflow-runner/pyproject.toml services/mckesson-onboard-workflow-runner/poetry.lock ./
RUN poetry install --only main --no-root --no-ansi
# mckesson_logging (packages/python/mckesson-onboard-logging) is not installed; it is put on the path. Copied here so the
# check below can import it the same way the runtime does.
COPY packages/python/mckesson-onboard-logging/src /srv/packages/python/mckesson-onboard-logging/src
# Fail the build, not the container start, if an editable install of a shared package drifts.
COPY packages/python/mckesson-onboard-shared-api/src /srv/packages/python/mckesson-onboard-shared-api/src
RUN PYTHONPATH=/srv/packages/python/mckesson-onboard-logging/src:/srv/packages/python/mckesson-onboard-shared-api/src .venv/bin/python -c "import mckesson_db, workflow_engine, authz_core, audit_core, onboard_jobs.registry, integration_core, integration_storage, mckesson_kafka, mckesson_logging, shared_api.onboarding_settings"


FROM python:3.11-slim AS runtime

# mckesson_logging (packages/python/mckesson-onboard-logging) and shared_api (packages/python/mckesson-onboard-shared-api, the onboarding
# settings models shared with case-service) are not installed as packages; they are put on the path.
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONPATH=/srv/packages/python/mckesson-onboard-logging/src:/srv/packages/python/mckesson-onboard-shared-api/src:/srv/services/mckesson-onboard-workflow-runner/src \
    PATH="/srv/services/mckesson-onboard-workflow-runner/.venv/bin:$PATH"

RUN groupadd --system --gid 1001 onboard \
 && useradd --system --uid 1001 --gid onboard --no-create-home --home-dir /nonexistent --shell /usr/sbin/nologin onboard

WORKDIR /srv/services/mckesson-onboard-workflow-runner
COPY --from=builder --chown=onboard:onboard /srv/services/mckesson-onboard-workflow-runner/.venv ./.venv
# The editable installs of mckesson_db, workflow_engine and authz_core point here.
COPY --from=builder --chown=onboard:onboard /srv/packages/python/mckesson-onboard-db/src /srv/packages/python/mckesson-onboard-db/src
COPY --from=builder --chown=onboard:onboard /srv/packages/python/mckesson-onboard-workflow-engine/src /srv/packages/python/mckesson-onboard-workflow-engine/src
COPY --from=builder --chown=onboard:onboard /srv/packages/python/mckesson-onboard-authz-core/src /srv/packages/python/mckesson-onboard-authz-core/src
COPY --from=builder --chown=onboard:onboard /srv/packages/python/mckesson-onboard-jobs/src /srv/packages/python/mckesson-onboard-jobs/src
COPY --from=builder --chown=onboard:onboard /srv/packages/python/mckesson-onboard-audit-core/src /srv/packages/python/mckesson-onboard-audit-core/src
COPY --from=builder --chown=onboard:onboard /srv/packages/python/mckesson-onboard-kafka/src /srv/packages/python/mckesson-onboard-kafka/src
COPY --from=builder --chown=onboard:onboard /srv/packages/python/mckesson-onboard-3party-integration-core/src /srv/packages/python/mckesson-onboard-3party-integration-core/src
COPY --from=builder --chown=onboard:onboard /srv/packages/python/blob-storage/mckesson-onboard-3party-integration-storage/src /srv/packages/python/blob-storage/mckesson-onboard-3party-integration-storage/src
COPY --chown=onboard:onboard packages/python/mckesson-onboard-logging/src /srv/packages/python/mckesson-onboard-logging/src
COPY --chown=onboard:onboard packages/python/mckesson-onboard-shared-api/src /srv/packages/python/mckesson-onboard-shared-api/src
COPY --chown=onboard:onboard services/mckesson-onboard-workflow-runner/src ./src

USER onboard
EXPOSE 8004

# Liveness only. Readiness (database reachable) is GET /ready. The same image runs the ingest process
# (`python -m app.ingest`), which serves its own /health on INGEST_HEALTH_PORT: the check follows it.
# (Kubernetes ignores HEALTHCHECK and uses the probes in the chart; this is for `docker run` and compose.)
HEALTHCHECK --interval=30s --timeout=3s --start-period=10s CMD \
    python -c "import os, urllib.request; urllib.request.urlopen('http://127.0.0.1:%s/health' % os.environ.get('INGEST_HEALTH_PORT', '8004'), timeout=2)"

CMD ["uvicorn", "--factory", "app.main:create_app", "--host", "0.0.0.0", "--port", "8004", "--app-dir", "src", "--no-access-log"]
