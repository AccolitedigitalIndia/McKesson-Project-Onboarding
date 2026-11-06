# syntax=docker/dockerfile:1.7
#
# Example service image. Build context is THIS directory (the service owns
# everything it needs; no cross-package COPY like apps/bff-customer):
#
#   docker build -t mckesson/example-service:local services/example-service
#
# Copy this file (and .dockerignore) when you add a new Python service.
#
# One image serves both roles:
#   app:      default CMD (uvicorn on :8002)
#   migrate:  docker run --rm -e DATABASE_URL=... mckesson/example-service:local alembic upgrade head
#             (the kind migrate Job, infra/k8s/local/jobs/example-service-migrate.yaml, does exactly this)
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
COPY pyproject.toml poetry.lock ./
RUN poetry install --only main --no-root --no-ansi


FROM ${PYTHON_IMAGE} AS runtime

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PATH="/app/.venv/bin:$PATH"

# uid/gid 1001 matches runAsUser/runAsGroup in infra/k8s/local/manifests/example-service.yaml.
RUN groupadd --system --gid 1001 lasso \
 && useradd --system --uid 1001 --gid lasso --home-dir /app --shell /usr/sbin/nologin lasso

WORKDIR /app

COPY --from=builder --chown=lasso:lasso /app/.venv ./.venv
COPY --chown=lasso:lasso src ./src
COPY --chown=lasso:lasso alembic ./alembic
COPY --chown=lasso:lasso alembic.ini ./

USER lasso

# 8002 everywhere: `pnpm dev`, docker-compose and the kind manifest/port mapping.
EXPOSE 8002

# /health returns 503 when PostgreSQL is unreachable, so this reports the
# container unhealthy too. python:slim has no curl; use the stdlib.
HEALTHCHECK --interval=15s --timeout=5s --start-period=10s --retries=3 \
  CMD ["python", "-c", "import sys, urllib.request; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8002/health', timeout=4).status == 200 else 1)"]

# --no-access-log: the request middleware already logs one structured line
# per request (and skips /health and /livez probes).
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8002", "--app-dir", "src", "--no-access-log"]
