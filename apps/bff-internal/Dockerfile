# syntax=docker/dockerfile:1.7
# Build context = the repo root, so the shared packages can be copied in:
#   docker build -f apps/bff-internal/Dockerfile -t mckesson/bff-internal:local .
# Mirrors apps/bff-customer/Dockerfile (same pinned Poetry, non-root user). The ignore rules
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
COPY apps/bff-internal/pyproject.toml apps/bff-internal/poetry.lock ./
RUN poetry install --only main --no-root --no-ansi


FROM python:3.11-slim AS runtime

# PYTHONPATH makes `mckesson_db` (the shared models and engine helpers) importable at runtime.
# The local-dev counterpart is the sys.path bootstrap in apps/bff-internal/src/app/__init__.py,
# which no-ops here because packages/python/db-migrations doesn't exist at that path.
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PATH="/app/.venv/bin:$PATH" \
    PYTHONPATH="/app/shared-py-src:/app/db-src:/app/shared-logging-src"

RUN groupadd --system --gid 1001 lasso \
 && useradd --system --uid 1001 --gid lasso --home-dir /app --shell /usr/sbin/nologin lasso

WORKDIR /app
COPY --from=builder --chown=lasso:lasso /app/.venv ./.venv
COPY --chown=lasso:lasso apps/bff-internal/src ./src
COPY --chown=lasso:lasso packages/python/auth-core/src ./shared-py-src
# Sessions in the database, the shared route interceptor and the sign-in backend that joins them
# to auth-core (MPL-351, ADR-0006): the same wiring as apps/bff-customer/Dockerfile.
COPY --chown=lasso:lasso packages/python/session-core/src ./shared-py-src
COPY --chown=lasso:lasso packages/python/authz-core/src ./shared-py-src
COPY --chown=lasso:lasso packages/python/session-login/src ./shared-py-src
# Only the models: the migrations are applied by the migrate Job, never by this service.
COPY --chown=lasso:lasso packages/python/db-migrations/src ./db-src
# Shared logging package (ADR-0005); PYTHONPATH makes `onboard_logging` importable.
COPY --chown=lasso:lasso packages/python/logging/src ./shared-logging-src

USER lasso
EXPOSE 8001

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8001", "--app-dir", "src", "--no-access-log"]
