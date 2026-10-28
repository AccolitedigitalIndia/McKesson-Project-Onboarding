# syntax=docker/dockerfile:1.7
# Build context = this directory:
#   docker build -t mckesson/example-service:local services/example-service
# Copy this file (and .dockerignore) when you add a new Python service.
FROM python:3.11-slim AS builder

ENV POETRY_VERSION=2.3.4 \
    POETRY_VIRTUALENVS_IN_PROJECT=true \
    POETRY_NO_INTERACTION=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

RUN pip install "poetry==${POETRY_VERSION}"

WORKDIR /app
COPY pyproject.toml poetry.lock ./
RUN poetry install --only main --no-root --no-ansi


FROM python:3.11-slim AS runtime

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PATH="/app/.venv/bin:$PATH"

RUN groupadd --system --gid 1001 lasso \
 && useradd --system --uid 1001 --gid lasso --home-dir /app --shell /usr/sbin/nologin lasso

WORKDIR /app
COPY --from=builder --chown=lasso:lasso /app/.venv ./.venv
COPY --chown=lasso:lasso src ./src

USER lasso
EXPOSE 8002

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8002", "--app-dir", "src"]
