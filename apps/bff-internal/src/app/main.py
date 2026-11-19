from app.routes import permissions
from fastapi import FastAPI

app = FastAPI(title="Internal API", version="0.1.0")
app.include_router(permissions.router)


@app.get("/health")
async def health() -> dict[str, str]:
    return {"status": "ok", "version": "0.1.0"}
