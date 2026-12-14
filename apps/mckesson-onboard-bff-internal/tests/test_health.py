from app.main import app
from fastapi import FastAPI
from fastapi.testclient import TestClient
from mckesson_logging import CorrelationMiddleware

client = TestClient(app)


def test_health() -> None:
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok", "version": "0.1.0"}


def test_health_carries_correlation_header() -> None:
    assert client.get("/health").headers["x-request-id"]


def test_unhandled_error_returns_reference_envelope() -> None:
    boom_app = FastAPI()
    boom_app.add_middleware(CorrelationMiddleware)

    @boom_app.get("/boom")
    async def boom() -> None:
        raise RuntimeError("secret detail")

    response = TestClient(boom_app, raise_server_exceptions=False).get(
        "/boom", headers={"X-Request-ID": "svc-ref"}
    )
    assert response.status_code == 500
    assert response.json()["error"]["reference"] == "svc-ref"
    assert "secret detail" not in response.text
