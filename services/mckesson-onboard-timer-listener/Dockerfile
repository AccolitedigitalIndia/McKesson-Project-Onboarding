# syntax=docker/dockerfile:1.7
#
# timer-listener image. Build context is the REPO ROOT, because the service uses the shared
# authz-core package (and the db package it depends on), like services/mckesson-onboard-invitation-service:
#
#   docker build -f services/mckesson-onboard-timer-listener/Dockerfile -t mckesson/timer-listener:local .
#
# It has no database. It needs the workflow runner's URL and its own event-source key, and Azure
# credentials for Service Bus (managed identity when deployed).
ARG PYTHON_IMAGE=python:3.11-slim

FROM ${PYTHON_IMAGE} AS builder

ENV POETRY_VERSION=2.3.4 \
    POETRY_VIRTUALENVS_IN_PROJECT=true \
    POETRY_NO_INTERACTION=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

RUN pip install "poetry==${POETRY_VERSION}"

# authz-core (the shared interceptor) is a path dependency, and it depends on db (mckesson_db).
# This service opens no database; the packages are only imported.
WORKDIR /srv/packages/python/mckesson-onboard-db
COPY packages/python/mckesson-onboard-db/pyproject.toml packages/python/mckesson-onboard-db/README.md ./
COPY packages/python/mckesson-onboard-db/src ./src

WORKDIR /srv/packages/python/mckesson-onboard-authz-core
COPY packages/python/mckesson-onboard-authz-core/pyproject.toml packages/python/mckesson-onboard-authz-core/README.md ./
COPY packages/python/mckesson-onboard-authz-core/src ./src

WORKDIR /srv/services/mckesson-onboard-timer-listener
COPY services/mckesson-onboard-timer-listener/pyproject.toml services/mckesson-onboard-timer-listener/poetry.lock ./
RUN poetry install --only main --no-root --no-ansi
# authz_core imports mckesson_logging, which is put on the path (not installed): the check needs it.
COPY packages/python/mckesson-onboard-logging/src /srv/packages/python/mckesson-onboard-logging/src
RUN PYTHONPATH=/srv/packages/python/mckesson-onboard-logging/src .venv/bin/python -c "import authz_core, mckesson_db, azure.servicebus"


FROM ${PYTHON_IMAGE} AS runtime

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONPATH=/srv/services/mckesson-onboard-timer-listener/src:/srv/shared-logging-src \
    PATH="/srv/services/mckesson-onboard-timer-listener/.venv/bin:$PATH"

# uid/gid 1001 matches the other services; set runAsUser/runAsGroup to 1001 in any k8s manifest.
RUN groupadd --system --gid 1001 onboard \
 && useradd --system --uid 1001 --gid onboard --no-create-home --home-dir /nonexistent --shell /usr/sbin/nologin onboard

WORKDIR /srv/services/mckesson-onboard-timer-listener

COPY --from=builder --chown=onboard:onboard /srv/services/mckesson-onboard-timer-listener/.venv ./.venv
# The editable installs of authz_core and mckesson_db point here.
COPY --from=builder --chown=onboard:onboard /srv/packages/python/mckesson-onboard-authz-core/src /srv/packages/python/mckesson-onboard-authz-core/src
COPY --from=builder --chown=onboard:onboard /srv/packages/python/mckesson-onboard-db/src /srv/packages/python/mckesson-onboard-db/src
# Shared logging package (ADR-0005); PYTHONPATH makes `mckesson_logging` importable.
COPY --chown=onboard:onboard packages/python/mckesson-onboard-logging/src /srv/shared-logging-src
COPY --chown=onboard:onboard services/mckesson-onboard-timer-listener/src ./src

USER onboard

EXPOSE 8008

# /livez is the liveness probe: it makes no outgoing call. python:slim has no curl; use the stdlib.
HEALTHCHECK --interval=15s --timeout=5s --start-period=10s --retries=3 \
  CMD ["python", "-c", "import sys, urllib.request; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8008/livez', timeout=4).status == 200 else 1)"]

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8008", "--app-dir", "src", "--no-access-log"]
