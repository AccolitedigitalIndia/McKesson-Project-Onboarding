# syntax=docker/dockerfile:1.7
# Build context = repo root (the shared auth-core package lives in packages/python):
#   docker build -t mckesson/bff-internal:local -f apps/bff-internal/Dockerfile .
# Mirrors apps/bff-customer/Dockerfile (same pinned Poetry, non-root user).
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

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PATH="/app/.venv/bin:$PATH" \
    PYTHONPATH="/app/shared-py-src"

RUN groupadd --system --gid 1001 lasso \
 && useradd --system --uid 1001 --gid lasso --home-dir /app --shell /usr/sbin/nologin lasso

WORKDIR /app
COPY --from=builder --chown=lasso:lasso /app/.venv ./.venv
COPY --chown=lasso:lasso apps/bff-internal/src ./src
COPY --chown=lasso:lasso packages/python/auth-core/src ./shared-py-src

USER lasso
EXPOSE 8001

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8001", "--app-dir", "src"]
