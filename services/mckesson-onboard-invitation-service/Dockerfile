# syntax=docker/dockerfile:1.7
#
# invitation-service image. Build context is the REPO ROOT, because the service uses the shared
# okta_client package, like services/mckesson-onboard-user-service does for mckesson_db:
#
#   docker build -f services/mckesson-onboard-invitation-service/Dockerfile -t mckesson/invitation-service:local .
#
# It has no database: users are recorded through the user-service (USER_SERVICE_URL). The Okta
# URL and token are read from Azure Key Vault at startup, so the container needs Azure credentials (managed identity when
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
# ../../packages/python/mckesson-onboard-okta-client, and the venv's shebangs must stay valid after the COPY.
WORKDIR /srv/packages/python/mckesson-onboard-okta-client
COPY packages/python/mckesson-onboard-okta-client/pyproject.toml packages/python/mckesson-onboard-okta-client/README.md ./
COPY packages/python/mckesson-onboard-okta-client/src ./src

# authz-core (the shared interceptor) is a path dependency too, and it depends on db
# (mckesson_db). This service opens no database; the package is only imported.
WORKDIR /srv/packages/python/mckesson-onboard-db
COPY packages/python/mckesson-onboard-db/pyproject.toml packages/python/mckesson-onboard-db/README.md ./
COPY packages/python/mckesson-onboard-db/src ./src

WORKDIR /srv/packages/python/mckesson-onboard-authz-core
COPY packages/python/mckesson-onboard-authz-core/pyproject.toml packages/python/mckesson-onboard-authz-core/README.md ./
COPY packages/python/mckesson-onboard-authz-core/src ./src

WORKDIR /srv/services/mckesson-onboard-invitation-service
COPY services/mckesson-onboard-invitation-service/pyproject.toml services/mckesson-onboard-invitation-service/poetry.lock ./
RUN poetry install --only main --no-root --no-ansi
# authz_core imports mckesson_logging, which is put on the path (not installed): the check needs it.
COPY packages/python/mckesson-onboard-logging/src /srv/packages/python/mckesson-onboard-logging/src
RUN PYTHONPATH=/srv/packages/python/mckesson-onboard-logging/src .venv/bin/python -c "import okta_client, authz_core, mckesson_db"


FROM ${PYTHON_IMAGE} AS runtime

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONPATH=/srv/services/mckesson-onboard-invitation-service/src:/srv/shared-logging-src \
    PATH="/srv/services/mckesson-onboard-invitation-service/.venv/bin:$PATH"

# uid/gid 1001 matches the other services; set runAsUser/runAsGroup to 1001 in any k8s manifest.
RUN groupadd --system --gid 1001 onboard \
 && useradd --system --uid 1001 --gid onboard --no-create-home --home-dir /nonexistent --shell /usr/sbin/nologin onboard

WORKDIR /srv/services/mckesson-onboard-invitation-service

COPY --from=builder --chown=onboard:onboard /srv/services/mckesson-onboard-invitation-service/.venv ./.venv
# The editable install of okta_client points here.
COPY --from=builder --chown=onboard:onboard /srv/packages/python/mckesson-onboard-okta-client/src /srv/packages/python/mckesson-onboard-okta-client/src
# The editable installs of authz_core and mckesson_db point here.
COPY --from=builder --chown=onboard:onboard /srv/packages/python/mckesson-onboard-authz-core/src /srv/packages/python/mckesson-onboard-authz-core/src
COPY --from=builder --chown=onboard:onboard /srv/packages/python/mckesson-onboard-db/src /srv/packages/python/mckesson-onboard-db/src
# Shared logging package (ADR-0005); PYTHONPATH makes `mckesson_logging` importable.
COPY --chown=onboard:onboard packages/python/mckesson-onboard-logging/src /srv/shared-logging-src
COPY --chown=onboard:onboard services/mckesson-onboard-invitation-service/src ./src

USER onboard

EXPOSE 8007

# /health returns 503 when the user-service is unreachable, so this reports the
# container unhealthy too. python:slim has no curl; use the stdlib.
HEALTHCHECK --interval=15s --timeout=5s --start-period=10s --retries=3 \
  CMD ["python", "-c", "import sys, urllib.request; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8007/health', timeout=4).status == 200 else 1)"]

# --no-access-log: CorrelationMiddleware already logs one structured line
# per request (and demotes /health and /livez probes).
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8007", "--app-dir", "src", "--no-access-log"]
