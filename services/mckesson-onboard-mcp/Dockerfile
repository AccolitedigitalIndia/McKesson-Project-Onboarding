# syntax=docker/dockerfile:1.7
# Build context = the repo root (mckesson_logging, packages/python/mckesson-onboard-logging, is copied in):
#   docker build -f services/mckesson-onboard-mcp/Dockerfile -t mckesson/onboard-mcp:local .
#   docker run --rm -p 8005:8005 -e ENVIRONMENT=production \
#     -e ONBOARD_MCP_RULE_SERVICE_URL=http://onboard-rules:8006 \
#     -e ONBOARD_MCP_SERVICE_KEY=<its key in onboard-rules' ONBOARD_RULES_TOKENS> \
#     -e ONBOARD_MCP_CLIENT_TOKENS='{"<24+ char credential>": "<user uid>"}' \
#     mckesson/onboard-mcp:local
# Requires poetry.lock: run `poetry lock` in services/mckesson-onboard-mcp first.
# The rule-engine tools (evaluate/verify) are not in the image: they are local-checkout only.
FROM python:3.11-slim AS builder

ENV POETRY_VERSION=2.3.4 \
    POETRY_VIRTUALENVS_IN_PROJECT=true \
    POETRY_NO_INTERACTION=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

RUN pip install "poetry==${POETRY_VERSION}"

WORKDIR /app
COPY services/mckesson-onboard-mcp/pyproject.toml services/mckesson-onboard-mcp/poetry.lock ./
RUN poetry install --only main --no-root --no-ansi


FROM python:3.11-slim AS runtime

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONPATH=/srv/packages/python/mckesson-onboard-logging/src \
    PATH="/app/.venv/bin:$PATH"

RUN groupadd --system --gid 1001 lasso \
 && useradd --system --uid 1001 --gid lasso --home-dir /app --shell /usr/sbin/nologin lasso

WORKDIR /app
COPY --from=builder --chown=lasso:lasso /app/.venv ./.venv
COPY --chown=lasso:lasso packages/python/mckesson-onboard-logging/src /srv/packages/python/mckesson-onboard-logging/src
COPY --chown=lasso:lasso services/mckesson-onboard-mcp/src ./src

USER lasso
EXPOSE 8005

CMD ["uvicorn", "onboard_mcp.main:app", "--host", "0.0.0.0", "--port", "8005", "--app-dir", "src", "--no-access-log"]
