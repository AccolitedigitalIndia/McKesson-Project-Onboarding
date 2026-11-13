# syntax=docker/dockerfile:1.7
#
# fact-catalog-service image. Build context is THIS directory (the service owns
# everything it needs; no cross-package COPY like apps/bff-customer):
#
#   docker build -t mckesson/fact-catalog-service:local services/fact-catalog-service
#
# One image serves both roles:
#   app:      default CMD (uvicorn on :8007)
#   migrate:  docker run --rm -e DATABASE_URL=... mckesson/fact-catalog-service:local alembic upgrade head
#   seed:     docker run --rm -e DATABASE_URL=... mckesson/fact-catalog-service:local python -m app.seed
#             (loads src/app/data/facts.yaml; idempotent; run after migrations)
#             (no kind/k8s manifests exist for this service yet; add them when it is deployed)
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

# PYTHONPATH: `python -m app.seed` needs `app` importable (uvicorn uses --app-dir src and
# alembic.ini prepends src, but a plain `python -m` does not).
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONPATH=/app/src \
    PATH="/app/.venv/bin:$PATH"

# uid/gid 1001 matches the other services; set runAsUser/runAsGroup to 1001 in any k8s manifest.
RUN groupadd --system --gid 1001 lasso \
 && useradd --system --uid 1001 --gid lasso --home-dir /app --shell /usr/sbin/nologin lasso

WORKDIR /app

COPY --from=builder --chown=lasso:lasso /app/.venv ./.venv
COPY --chown=lasso:lasso src ./src
COPY --chown=lasso:lasso alembic ./alembic
COPY --chown=lasso:lasso alembic.ini ./

USER lasso

# 8007: `pnpm dev` and docker-compose (example-service 8002, onboard-rules store 8003, rule API 8004, onboard-mcp 8005, decision service 8006).
EXPOSE 8007

# /health returns 503 when PostgreSQL is unreachable, so this reports the
# container unhealthy too. python:slim has no curl; use the stdlib.
HEALTHCHECK --interval=15s --timeout=5s --start-period=10s --retries=3 \
  CMD ["python", "-c", "import sys, urllib.request; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8007/health', timeout=4).status == 200 else 1)"]

# --no-access-log: the request middleware already logs one structured line
# per request (and skips /health and /livez probes).
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8007", "--app-dir", "src", "--no-access-log"]
