# syntax=docker/dockerfile:1.7

# The user service: CRUD for users in the shared onboard schema. Internal-only (never exposed to
# a browser). It does NOT run migrations: the db-migrate image owns the schema.
#
# Build context is the repo root, because the service uses the shared mckesson_db package:
#   docker build -f services/mckesson-onboard-user-service/Dockerfile -t mckesson/user-service:local .
#   docker run --rm -p 8003:8003 -e DATABASE_URL=postgresql://user:pass@host:5432/db -e 'USER_SERVICE_TOKENS={"bff-internal":"<24+ chars>"}' \
#     mckesson/user-service:local
FROM python:3.11-slim AS builder

ENV POETRY_VERSION=2.3.4 \
    POETRY_VIRTUALENVS_IN_PROJECT=true \
    POETRY_NO_INTERACTION=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

RUN pip install "poetry==${POETRY_VERSION}"

# Same paths as in the repo, and the same in both stages: the service's pyproject points at
# ../../packages/python/mckesson-onboard-db, and the venv's shebangs must stay valid after the COPY.
WORKDIR /srv/packages/python/mckesson-onboard-db
COPY packages/python/mckesson-onboard-db/pyproject.toml packages/python/mckesson-onboard-db/README.md ./
COPY packages/python/mckesson-onboard-db/src ./src

# authz-core (the shared interceptor) is a path dependency too, and session-core depends on it.
WORKDIR /srv/packages/python/mckesson-onboard-authz-core
COPY packages/python/mckesson-onboard-authz-core/pyproject.toml packages/python/mckesson-onboard-authz-core/README.md ./
COPY packages/python/mckesson-onboard-authz-core/src ./src

# audit-core (the @audited decorator, MPL-1184) is a path dependency too.
WORKDIR /srv/packages/python/mckesson-onboard-audit-core
COPY packages/python/mckesson-onboard-audit-core/pyproject.toml packages/python/mckesson-onboard-audit-core/README.md ./
COPY packages/python/mckesson-onboard-audit-core/src ./src

# session-core (who is calling) is a path dependency too and itself depends on db.
WORKDIR /srv/packages/python/mckesson-onboard-session-core
COPY packages/python/mckesson-onboard-session-core/pyproject.toml packages/python/mckesson-onboard-session-core/README.md ./
COPY packages/python/mckesson-onboard-session-core/src ./src

WORKDIR /srv/services/mckesson-onboard-user-service
COPY services/mckesson-onboard-user-service/pyproject.toml services/mckesson-onboard-user-service/poetry.lock ./
RUN poetry install --only main --no-root --no-ansi
# authz_core imports mckesson_logging, which is put on the path (not installed): the check needs it.
COPY packages/python/mckesson-onboard-logging/src /srv/packages/python/mckesson-onboard-logging/src
# Fail the build, not the container start, if the editable install of mckesson_db drifts.
RUN PYTHONPATH=/srv/packages/python/mckesson-onboard-logging/src .venv/bin/python -c "import mckesson_db, session_core, authz_core, audit_core"


FROM python:3.11-slim AS runtime

# mckesson_logging (packages/python/mckesson-onboard-logging) is not installed as a package; it is put on the path.
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONPATH=/srv/packages/python/mckesson-onboard-logging/src \
    PATH="/srv/services/mckesson-onboard-user-service/.venv/bin:$PATH"

RUN groupadd --system --gid 1001 onboard \
 && useradd --system --uid 1001 --gid onboard --no-create-home --home-dir /nonexistent --shell /usr/sbin/nologin onboard

WORKDIR /srv/services/mckesson-onboard-user-service
COPY --from=builder --chown=onboard:onboard /srv/services/mckesson-onboard-user-service/.venv ./.venv
# The editable install of mckesson_db points here.
COPY --from=builder --chown=onboard:onboard /srv/packages/python/mckesson-onboard-db/src /srv/packages/python/mckesson-onboard-db/src
COPY --from=builder --chown=onboard:onboard /srv/packages/python/mckesson-onboard-session-core/src /srv/packages/python/mckesson-onboard-session-core/src
COPY --from=builder --chown=onboard:onboard /srv/packages/python/mckesson-onboard-authz-core/src /srv/packages/python/mckesson-onboard-authz-core/src
COPY --from=builder --chown=onboard:onboard /srv/packages/python/mckesson-onboard-audit-core/src /srv/packages/python/mckesson-onboard-audit-core/src
COPY --chown=onboard:onboard packages/python/mckesson-onboard-logging/src /srv/packages/python/mckesson-onboard-logging/src
COPY --chown=onboard:onboard services/mckesson-onboard-user-service/src ./src

USER onboard
EXPOSE 8003

# Liveness only. Readiness (database reachable) is GET /ready.
HEALTHCHECK --interval=30s --timeout=3s --start-period=10s CMD \
    python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8003/health', timeout=2)"

CMD ["uvicorn", "--factory", "app.main:create_app", "--host", "0.0.0.0", "--port", "8003", "--app-dir", "src", "--no-access-log"]
