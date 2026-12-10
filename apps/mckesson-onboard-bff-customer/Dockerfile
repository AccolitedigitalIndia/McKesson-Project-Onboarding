# syntax=docker/dockerfile:1.7

# Base image pinned by tag only; not by digest. For a PoC this is an
# accepted tradeoff, but pin to python:3.11-slim@sha256:<digest> for
# stronger supply-chain posture. Update the digest via:
#   docker pull python:3.11-slim
#   docker images --digests python:3.11-slim | awk 'NR==2 {print $3}'
FROM python:3.11-slim AS builder

ENV POETRY_VERSION=2.3.4 \
    POETRY_VIRTUALENVS_IN_PROJECT=true \
    POETRY_NO_INTERACTION=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

RUN pip install "poetry==${POETRY_VERSION}"

# Build the venv at the same path it'll live at in the runtime stage so
# the shebangs baked into console scripts (uvicorn, fastapi, pip, ...)
# resolve to an interpreter that still exists after the COPY.
#
# Build context is the repo root (see the CI pipeline), so COPY
# sources are `apps/mckesson-onboard-bff-customer/...` and `packages/python/mckesson-onboard-shared-api/...`.
# The repo-root .dockerignore scopes the context.
WORKDIR /app
COPY apps/mckesson-onboard-bff-customer/pyproject.toml apps/mckesson-onboard-bff-customer/poetry.lock ./
RUN poetry install --only main --no-root --no-ansi


FROM python:3.11-slim AS runtime

# PYTHONPATH makes `shared_api` importable at runtime. The local-dev
# counterpart is the sys.path bootstrap in apps/mckesson-onboard-bff-customer/src/app/__init__.py;
# that bootstrap no-ops in this image because `packages/python/mckesson-onboard-shared-api/src`
# doesn't exist at the same relative path inside the container.
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PATH="/app/.venv/bin:$PATH" \
    PYTHONPATH="/app/shared-py-src:/app/shared-logging-src"

RUN groupadd --system --gid 1001 onboard \
 && useradd --system --uid 1001 --gid onboard --home-dir /app --shell /usr/sbin/nologin onboard

WORKDIR /app

COPY --from=builder --chown=onboard:onboard /app/.venv ./.venv
COPY --chown=onboard:onboard apps/mckesson-onboard-bff-customer/src ./src
COPY --chown=onboard:onboard packages/python/mckesson-onboard-shared-api/src ./shared-py-src
COPY --chown=onboard:onboard packages/python/mckesson-onboard-auth-core/src ./shared-py-src
COPY --chown=onboard:onboard packages/python/mckesson-onboard-session-core/src ./shared-py-src
COPY --chown=onboard:onboard packages/python/mckesson-onboard-authz-core/src ./shared-py-src
COPY --chown=onboard:onboard packages/python/mckesson-onboard-session-login/src ./shared-py-src
COPY --chown=onboard:onboard packages/python/mckesson-onboard-db/src ./shared-py-src
COPY --chown=onboard:onboard packages/python/mckesson-onboard-okta-client/src ./shared-py-src
COPY --chown=onboard:onboard packages/python/mckesson-onboard-thirdparty-client/src ./shared-py-src
COPY --chown=onboard:onboard packages/python/mckesson-onboard-logging/src ./shared-logging-src

# Seed/link scripts (`python scripts/seed_customers.py`, `scripts/link_user.py`), run by the
# Kubernetes seed Job and `kind-local link-user`. The database schema is not created from this
# image: migrations run as their own step from the db-migrate image
# (packages/python/mckesson-onboard-db/Dockerfile), so this service carries no migration code.
COPY --chown=onboard:onboard apps/mckesson-onboard-bff-customer/scripts/seed_customers.py apps/mckesson-onboard-bff-customer/scripts/link_user.py ./scripts/

USER onboard

EXPOSE 8000

# --forwarded-allow-ips=* tells uvicorn to trust X-Forwarded-* headers
# from any peer. Safe TODAY because Container Apps' Envoy is the only
# network path into this container — nothing else can reach port 8000.
# NOT safe if a future change puts another workload in the same VNet or
# inserts an additional proxy. See the TOPOLOGY ASSUMPTION block in
# apps/mckesson-onboard-bff-customer/src/app/limiter.py for the paired rate-limiter concern and
# the mitigation (tighten to explicit CIDR, or drop in favor of strict
# header validation) when that day comes.
#
# --no-access-log disables uvicorn's plaintext access logger. Our
# StructlogContextMiddleware (apps/mckesson-onboard-bff-customer/src/app/middleware.py) already
# emits a structured `request_completed` event per request, with
# request_id/method/path/status_code/duration_ms — strictly more useful
# than uvicorn's plaintext line, and it correctly skips /health and
# /healthz. Without this flag, every request was logged twice and
# Container Apps' liveness/readiness probes spammed the log stream.
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--app-dir", "src", "--forwarded-allow-ips", "*", "--no-access-log"]
