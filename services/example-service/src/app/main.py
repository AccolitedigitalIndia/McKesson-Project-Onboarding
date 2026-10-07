# Reference scaffold only — not wired up to any BFF or deploy pipeline yet.
#
# services/ holds internal-only backends that sit BEHIND a BFF (apps/bff-customer,
# apps/bff-internal) — e.g. auth-service, notification-service, user-service,
# billing-service. Unlike apps/*, nothing here is called directly by a browser;
# a BFF would call this over internal HTTP/gRPC. Copy this layout when a real
# internal service gets built.
from fastapi import FastAPI

app = FastAPI(title="Example Service", version="0.1.0")


@app.get("/health")
async def health() -> dict[str, str]:
    return {"status": "ok", "version": "0.1.0"}
