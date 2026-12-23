# syntax=docker/dockerfile:1.7
# Build context = the repo root, so the shared packages can be copied in:
#   docker build -f apps/mckesson-onboard-bff-internal/Dockerfile -t mckesson/bff-internal:local .
# Mirrors apps/mckesson-onboard-bff-customer/Dockerfile (same pinned Poetry, non-root user). The ignore rules
# are in Dockerfile.dockerignore next to this file, not the repo-root .dockerignore.
FROM python:3.11-slim AS builder

ENV POETRY_VERSION=2.3.4 \
    POETRY_VIRTUALENVS_IN_PROJECT=true \
    POETRY_NO_INTERACTION=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

RUN pip install "poetry==${POETRY_VERSION}"

# venv is built at the path it lives at in the runtime stage (shebangs).
WORKDIR /app
COPY apps/mckesson-onboard-bff-internal/pyproject.toml apps/mckesson-onboard-bff-internal/poetry.lock ./
RUN poetry install --only main --no-root --no-ansi


FROM python:3.11-slim AS runtime

# PYTHONPATH makes `mckesson_db` (the shared models and engine helpers) importable at runtime.
# The local-dev counterpart is the sys.path bootstrap in apps/mckesson-onboard-bff-internal/src/app/__init__.py,
# which no-ops here because packages/python/mckesson-onboard-db doesn't exist at that path.
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PATH="/app/.venv/bin:$PATH" \
    PYTHONPATH="/app/shared-py-src:/app/db-src:/app/shared-logging-src:/app/schemas-src"

RUN groupadd --system --gid 1001 onboard \
 && useradd --system --uid 1001 --gid onboard --home-dir /app --shell /usr/sbin/nologin onboard

WORKDIR /app
COPY --from=builder --chown=onboard:onboard /app/.venv ./.venv
COPY --chown=onboard:onboard apps/mckesson-onboard-bff-internal/src ./src
COPY --chown=onboard:onboard packages/python/mckesson-onboard-auth-core/src ./shared-py-src
# Sessions in the database, the shared route interceptor and the sign-in backend that joins them
# to auth-core (MPL-351, ADR-0006): the same wiring as apps/mckesson-onboard-bff-customer/Dockerfile.
COPY --chown=onboard:onboard packages/python/mckesson-onboard-session-core/src ./shared-py-src
COPY --chown=onboard:onboard packages/python/mckesson-onboard-authz-core/src ./shared-py-src
COPY --chown=onboard:onboard packages/python/mckesson-onboard-session-login/src ./shared-py-src
# Only the models: the migrations are applied by the migrate Job, never by this service.
COPY --chown=onboard:onboard packages/python/mckesson-onboard-db/src ./db-src
# Shared logging package (ADR-0005); PYTHONPATH makes `mckesson_logging` importable.
COPY --chown=onboard:onboard packages/python/mckesson-onboard-logging/src ./shared-logging-src
# Shared API contract (the Command Center queue); PYTHONPATH makes `shared_api` importable.
COPY --chown=onboard:onboard packages/python/mckesson-onboard-shared-api/src ./schemas-src

# The published documents (PUBLIC_DOCS=true, dev and qa only) are read from /app/docs/public.
COPY --chown=onboard:onboard docs/public ./docs/public

USER onboard
EXPOSE 8001

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8001", "--app-dir", "src", "--no-access-log"]
