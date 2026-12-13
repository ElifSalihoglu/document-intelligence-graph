from fastapi.testclient import TestClient

from document_intelligence.config import Settings
from document_intelligence.main import create_app


def test_health_returns_ok() -> None:
    # Entering the context manager runs startup/shutdown, proving the app
    # boots with no external services or credentials configured.
    with TestClient(create_app(Settings())) as client:
        response = client.get("/health")

    assert response.status_code == 200
    assert response.headers["content-type"] == "application/json"
    assert response.json() == {"status": "ok"}


def test_health_rejects_other_methods() -> None:
    with TestClient(create_app(Settings())) as client:
        assert client.post("/health").status_code == 405
