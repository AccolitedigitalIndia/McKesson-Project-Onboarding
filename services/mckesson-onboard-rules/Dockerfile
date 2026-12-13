# syntax=docker/dockerfile:1.7

# onboard-rules: the rule service (rules, drafts, approvals, validation). Internal-only (never
# exposed to a browser); the MCP server and the staff BFF call it with their own service key.
# It does NOT run migrations: packages/python/mckesson-onboard-db (the db-migrate image) owns the schema.
#
# Build context is the repo root, because the service uses the shared mckesson_db and authz_core
# packages:
#   docker build -f services/mckesson-onboard-rules/Dockerfile -t mckesson/onboard-rules:local .
#   docker run --rm -p 8006:8006 -e ENVIRONMENT=production \
#     -e DATABASE_URL=postgresql://user:pass@host:5432/db \
#     -e 'ONBOARD_RULES_TOKENS={"onboard-mcp":"<24+ chars>","bff-internal":"<24+ chars>"}' \
#     mckesson/onboard-rules:local
#
# Python is pinned to 3.11 in both stages (repo baseline: `python = "^3.11"`, ruff/mypy target
# py311). Pin by digest for stronger supply-chain posture; see apps/mckesson-onboard-bff-customer/Dockerfile.
ARG PYTHON_IMAGE=python:3.11-slim

FROM ${PYTHON_IMAGE} AS builder

ENV POETRY_VERSION=2.3.4 \
    POETRY_VIRTUALENVS_IN_PROJECT=true \
    POETRY_NO_INTERACTION=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

RUN pip install "poetry==${POETRY_VERSION}"

# Same paths as in the repo, and the same in both stages: the service's pyproject points at
# ../../packages/python/..., and the venv's shebangs must stay valid after the COPY.
WORKDIR /srv/packages/python/mckesson-onboard-db
COPY packages/python/mckesson-onboard-db/pyproject.toml packages/python/mckesson-onboard-db/README.md ./
COPY packages/python/mckesson-onboard-db/src ./src

WORKDIR /srv/packages/python/mckesson-onboard-authz-core
COPY packages/python/mckesson-onboard-authz-core/pyproject.toml packages/python/mckesson-onboard-authz-core/README.md ./
COPY packages/python/mckesson-onboard-authz-core/src ./src

WORKDIR /srv/services/mckesson-onboard-rules
COPY services/mckesson-onboard-rules/pyproject.toml services/mckesson-onboard-rules/poetry.lock ./
RUN poetry install --only main --no-root --no-ansi
# authz_core imports mckesson_logging, which is put on the path (not installed): the check needs it.
COPY packages/python/mckesson-onboard-logging/src /srv/packages/python/mckesson-onboard-logging/src
# Fail the build, not the container start, if the editable installs drift.
RUN PYTHONPATH=/srv/packages/python/mckesson-onboard-logging/src .venv/bin/python -c "import mckesson_db, authz_core"


FROM ${PYTHON_IMAGE} AS runtime

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONPATH=/srv/packages/python/mckesson-onboard-logging/src \
    PATH="/srv/services/mckesson-onboard-rules/.venv/bin:$PATH"

# uid/gid 1001 matches the other services; set runAsUser/runAsGroup to 1001 in any k8s manifest.
RUN groupadd --system --gid 1001 lasso \
 && useradd --system --uid 1001 --gid lasso --no-create-home --home-dir /nonexistent --shell /usr/sbin/nologin lasso

WORKDIR /srv/services/mckesson-onboard-rules
COPY --from=builder --chown=lasso:lasso /srv/services/mckesson-onboard-rules/.venv ./.venv
# The editable installs of mckesson_db and authz_core point here.
COPY --from=builder --chown=lasso:lasso /srv/packages/python/mckesson-onboard-db/src /srv/packages/python/mckesson-onboard-db/src
COPY --from=builder --chown=lasso:lasso /srv/packages/python/mckesson-onboard-authz-core/src /srv/packages/python/mckesson-onboard-authz-core/src
COPY --chown=lasso:lasso packages/python/mckesson-onboard-logging/src /srv/packages/python/mckesson-onboard-logging/src
COPY --chown=lasso:lasso services/mckesson-onboard-rules/src ./src

USER lasso

# 8006: `pnpm dev` and docker-compose (example-service uses 8002).
EXPOSE 8006

# /health is public and returns 503 when PostgreSQL is unreachable, so this reports the container
# unhealthy too. python:slim has no curl; use the stdlib.
HEALTHCHECK --interval=15s --timeout=5s --start-period=10s --retries=3 \
  CMD ["python", "-c", "import sys, urllib.request; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8006/health', timeout=4).status == 200 else 1)"]

# --no-access-log: the correlation middleware already logs one structured line per request.
CMD ["uvicorn", "onboard_rules.main:app", "--host", "0.0.0.0", "--port", "8006", "--app-dir", "src", "--no-access-log"]
