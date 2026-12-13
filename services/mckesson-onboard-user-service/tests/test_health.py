from fastapi.testclient import TestClient

from app.main import create_app
from testing.helpers import make_settings


def test_health() -> None:
    app = create_app(make_settings())
    with TestClient(app) as client:  # the engine is lazy: no connection is made
        response = client.get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok", "version": "0.1.0"}


def test_ready_is_503_when_the_database_is_unreachable() -> None:
    app = create_app(make_settings())
    with TestClient(app) as client:
        response = client.get("/ready")
    assert response.status_code == 503
    assert response.json()["code"] == "not_ready"
