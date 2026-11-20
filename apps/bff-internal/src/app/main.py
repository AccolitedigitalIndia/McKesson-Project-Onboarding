from app.routes import permissions
from fastapi import FastAPI
from onboard_logging import CorrelationMiddleware, configure_logging, get_logger, init_telemetry

configure_logging()
log = get_logger(__name__)

app = FastAPI(title="Internal API", version="0.1.0")
app.add_middleware(CorrelationMiddleware)
init_telemetry(app)  # no-op export unless OTEL_EXPORTER_OTLP_ENDPOINT is set
app.include_router(permissions.router)


@app.get("/health")
async def health() -> dict[str, str]:
    return {"status": "ok", "version": "0.1.0"}
