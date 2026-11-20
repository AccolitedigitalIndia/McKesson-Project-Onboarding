from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from app.db.engine import check_db_configuration, dispose_engine
from app.routes import permissions
from fastapi import FastAPI


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    check_db_configuration()  # a bad DATABASE_URL / DB_* value stops the start-up
    yield
    await dispose_engine()


app = FastAPI(title="Internal API", version="0.1.0", lifespan=lifespan)
app.include_router(permissions.router)


@app.get("/health")
async def health() -> dict[str, str]:
    return {"status": "ok", "version": "0.1.0"}
