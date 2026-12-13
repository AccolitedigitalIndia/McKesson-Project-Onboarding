# syntax=docker/dockerfile:1.7

# The database migrations as their own image: Alembic, the migrations and the models, and nothing
# from any service. Deployments run this image as a separate step (the db-migrate Job) before the
# services start, so no service image carries migration code or depends on it.
#
# Build context is this folder:
#   docker build -t mckesson/db-migrate:local packages/python/mckesson-onboard-db
#
# Run (DATABASE_URL is the only configuration; the default command applies every migration):
#   docker run --rm -e DATABASE_URL=postgresql://user:pass@host:5432/db mckesson/db-migrate:local
#   docker run --rm -e DATABASE_URL=... mckesson/db-migrate:local alembic check

FROM python:3.11-slim AS builder

ENV POETRY_VERSION=2.3.4 \
    POETRY_VIRTUALENVS_IN_PROJECT=true \
    POETRY_NO_INTERACTION=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

RUN pip install "poetry==${POETRY_VERSION}"

# The venv is built at the path it runs from, so the shebangs of its console scripts stay valid
# after the COPY into the runtime stage.
WORKDIR /app
COPY pyproject.toml poetry.lock README.md ./
RUN poetry install --only main --no-root --no-ansi


FROM python:3.11-slim AS runtime

# The models are imported from /app/src through PYTHONPATH (migrations/env.py compares the migrated
# database with them), so the package itself does not need to be installed.
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PATH="/app/.venv/bin:$PATH" \
    PYTHONPATH="/app/src"

RUN groupadd --system --gid 1001 migrate \
 && useradd --system --uid 1001 --gid migrate --home-dir /app --shell /usr/sbin/nologin migrate

WORKDIR /app

COPY --from=builder --chown=migrate:migrate /app/.venv ./.venv
COPY --chown=migrate:migrate alembic.ini ./alembic.ini
COPY --chown=migrate:migrate migrations ./migrations
COPY --chown=migrate:migrate src ./src

USER migrate

# A Job runs to completion: apply every pending migration and exit. A second run is a no-op, and
# two at once are safe (an advisory lock serialises them).
CMD ["alembic", "upgrade", "head"]
