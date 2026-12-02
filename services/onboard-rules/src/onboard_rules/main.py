# Rule service (onboard-rules): CRUD, drafts, versions, status workflow, validation, audit.
# Internal-only backend: called by the MCP server / BFF over HTTP, never by a browser.
from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from sqlalchemy.orm import Session

from . import __version__
from .config import get_settings
from .db import get_engine
from .errors import ServiceError
from .routers import catalog, health, rules, validation
from .seed import seed_if_empty
from .service import get_catalog


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    # The schema is created by the migrations (packages/python/db-migrations), not here.
    settings = get_settings()
    if settings.seed_on_start:
        with Session(get_engine()) as session:
            seed_if_empty(session, get_catalog(), settings.seed_reviewer_email)
    yield


app = FastAPI(title="Onboard Rules Service", version=__version__, lifespan=lifespan)


@app.exception_handler(ServiceError)
async def service_error_handler(_: Request, exc: ServiceError) -> JSONResponse:
    return JSONResponse(
        status_code=exc.status_code,
        content={"error": {"code": exc.code, "message": exc.message, "issues": exc.issues}},
    )


# validation first: /rules/validate must not be read as /rules/{rule_id}
app.include_router(validation.router)
app.include_router(rules.router)
app.include_router(catalog.router)
app.include_router(health.router)
