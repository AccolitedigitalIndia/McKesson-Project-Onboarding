# syntax=docker/dockerfile:1.7
#
# onboard-rules image. Build context is the REPO ROOT (like apps/bff-customer), because this
# service imports the shared packages/python/rule-schema package; COPY sources are
# `services/onboard-rules/...` and `packages/python/rule-schema/...`. The service has its own
# Dockerfile.dockerignore (the root .dockerignore excludes services/):
#
#   docker build -f services/onboard-rules/Dockerfile -t mckesson/onboard-rules:local .
#
# `src/` holds BOTH code bases (app = rules store, onboard_rules = rule API), so one image
# can run either. Default is the rules store; for the rule API override the command:
#   docker run -p 8004:8004 mckesson/onboard-rules:local \
#     uvicorn onboard_rules.main:app --host 0.0.0.0 --port 8004 --app-dir src
#
# One image serves these roles:
#   app:      default CMD (uvicorn on :8003)
#   migrate:  docker run --rm -e DATABASE_URL=... mckesson/onboard-rules:local alembic upgrade head
#             (no kind/k8s manifests exist for onboard-rules yet; add them when it is deployed)
#
# Python is pinned to 3.11 in both stages (repo baseline: `python = "^3.11"`,
# ruff/mypy target py311, CI image python3.11). Pin by digest for stronger
# supply-chain posture — see apps/bff-customer/Dockerfile for the recipe.
ARG PYTHON_IMAGE=python:3.11-slim

FROM ${PYTHON_IMAGE} AS builder

ENV POETRY_VERSION=2.3.4 \
    POETRY_VIRTUALENVS_IN_PROJECT=true \
    POETRY_NO_INTERACTION=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

RUN pip install "poetry==${POETRY_VERSION}"

# Same path as the runtime stage so console-script shebangs stay valid.
WORKDIR /app
COPY services/onboard-rules/pyproject.toml services/onboard-rules/poetry.lock ./
RUN poetry install --only main --no-root --no-ansi


FROM ${PYTHON_IMAGE} AS runtime

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PATH="/app/.venv/bin:$PATH"

# uid/gid 1001 matches the other services; set runAsUser/runAsGroup to 1001 in any k8s manifest.
RUN groupadd --system --gid 1001 lasso \
 && useradd --system --uid 1001 --gid lasso --home-dir /app --shell /usr/sbin/nologin lasso

WORKDIR /app

COPY --from=builder --chown=lasso:lasso /app/.venv ./.venv
COPY --chown=lasso:lasso services/onboard-rules/src ./src
# The shared rule format, importable as `rule_schema` (run with --app-dir src).
COPY --chown=lasso:lasso packages/python/rule-schema/src/rule_schema ./src/rule_schema
COPY --chown=lasso:lasso services/onboard-rules/alembic ./alembic
COPY --chown=lasso:lasso services/onboard-rules/alembic.ini ./

USER lasso

# 8003: `pnpm dev` and docker-compose (example-service uses 8002).
EXPOSE 8003

# /health returns 503 when PostgreSQL is unreachable, so this reports the
# container unhealthy too. python:slim has no curl; use the stdlib.
HEALTHCHECK --interval=15s --timeout=5s --start-period=10s --retries=3 \
  CMD ["python", "-c", "import sys, urllib.request; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8003/health', timeout=4).status == 200 else 1)"]

# --no-access-log: the request middleware already logs one structured line
# per request (and skips /health and /livez probes).
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8003", "--app-dir", "src", "--no-access-log"]
