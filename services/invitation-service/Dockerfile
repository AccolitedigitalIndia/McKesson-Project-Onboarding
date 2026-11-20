# syntax=docker/dockerfile:1.7
#
# invitation-service image. Build context is the REPO ROOT, because the service uses the shared
# mckesson_db package (onboard.user), like services/user-service:
#
#   docker build -f services/invitation-service/Dockerfile -t mckesson/invitation-service:local .
#
# It does not run migrations: the db-migrate image owns the schema. The Okta URL and token are read
# from Azure Key Vault at startup, so the container needs Azure credentials (managed identity when
# deployed, or AZURE_CLIENT_ID / AZURE_TENANT_ID / AZURE_CLIENT_SECRET locally).
ARG PYTHON_IMAGE=python:3.11-slim

FROM ${PYTHON_IMAGE} AS builder

ENV POETRY_VERSION=2.3.4 \
    POETRY_VIRTUALENVS_IN_PROJECT=true \
    POETRY_NO_INTERACTION=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

RUN pip install "poetry==${POETRY_VERSION}"

# Same paths as in the repo, and the same in both stages: the service's pyproject points at
# ../../packages/python/db-migrations, and the venv's shebangs must stay valid after the COPY.
WORKDIR /srv/packages/python/db-migrations
COPY packages/python/db-migrations/pyproject.toml packages/python/db-migrations/README.md ./
COPY packages/python/db-migrations/src ./src

WORKDIR /srv/services/invitation-service
COPY services/invitation-service/pyproject.toml services/invitation-service/poetry.lock ./
RUN poetry install --only main --no-root --no-ansi
RUN .venv/bin/python -c "import mckesson_db"


FROM ${PYTHON_IMAGE} AS runtime

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONPATH=/srv/services/invitation-service/src \
    PATH="/srv/services/invitation-service/.venv/bin:$PATH"

# uid/gid 1001 matches the other services; set runAsUser/runAsGroup to 1001 in any k8s manifest.
RUN groupadd --system --gid 1001 lasso \
 && useradd --system --uid 1001 --gid lasso --no-create-home --home-dir /nonexistent --shell /usr/sbin/nologin lasso

WORKDIR /srv/services/invitation-service

COPY --from=builder --chown=lasso:lasso /srv/services/invitation-service/.venv ./.venv
# The editable install of mckesson_db points here.
COPY --from=builder --chown=lasso:lasso /srv/packages/python/db-migrations/src /srv/packages/python/db-migrations/src
COPY --chown=lasso:lasso services/invitation-service/src ./src

USER lasso

EXPOSE 8007

# /health returns 503 when PostgreSQL is unreachable, so this reports the
# container unhealthy too. python:slim has no curl; use the stdlib.
HEALTHCHECK --interval=15s --timeout=5s --start-period=10s --retries=3 \
  CMD ["python", "-c", "import sys, urllib.request; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8007/health', timeout=4).status == 200 else 1)"]

# --no-access-log: the request middleware already logs one structured line
# per request (and skips /health and /livez probes).
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8007", "--app-dir", "src", "--no-access-log"]
