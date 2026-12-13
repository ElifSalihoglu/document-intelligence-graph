"""Integration tests against a real Neo4j.

Start it with `docker compose up -d --wait` (needs NEO4J_PASSWORD in the root .env),
then run `uv run pytest -m integration`. Skipped when no password is configured.
"""

import asyncio

import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr

from document_intelligence.config import ENV_FILE, Settings
from document_intelligence.database import create_driver
from document_intelligence.main import create_app

pytestmark = pytest.mark.integration


@pytest.fixture
def real_settings() -> Settings:
    # Explicitly read the real root .env / environment, unlike the isolated unit tests.
    settings = Settings(_env_file=ENV_FILE)
    if settings.neo4j_password is None:
        pytest.skip("NEO4J_PASSWORD is not configured")
    return settings


def test_ready_against_real_neo4j(real_settings: Settings) -> None:
    with TestClient(create_app(real_settings)) as client:
        response = client.get("/ready")
    assert response.status_code == 200
    assert response.json()["status"] == "ready"


def test_wrong_password_is_reported_unavailable(real_settings: Settings) -> None:
    settings = real_settings.model_copy(update={"neo4j_password": SecretStr("definitely-wrong")})
    with TestClient(create_app(settings)) as client:
        response = client.get("/ready")
        assert client.get("/health").status_code == 200
    assert response.status_code == 503
    assert response.json()["reason"] == "unavailable"
    assert "definitely-wrong" not in response.text


def test_query_roundtrip(real_settings: Settings) -> None:
    async def run() -> int:
        driver = create_driver(real_settings)
        assert driver is not None
        try:
            records, _, _ = await driver.execute_query("RETURN 1 AS n")
            return records[0]["n"]
        finally:
            await driver.close()

    assert asyncio.run(run()) == 1
