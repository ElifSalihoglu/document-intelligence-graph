import asyncio
import logging

import pytest
from fastapi.testclient import TestClient
from neo4j.exceptions import AuthError, ServiceUnavailable

from document_intelligence.config import Settings
from document_intelligence.main import create_app

PASSWORD = "s3cret-value"


class FakeDriver:
    def __init__(self, error: BaseException | None = None, delay: float = 0) -> None:
        self.error = error
        self.delay = delay
        self.closed = False

    async def verify_connectivity(self) -> None:
        await asyncio.sleep(self.delay)
        if self.error:
            raise self.error

    async def close(self) -> None:
        self.closed = True


def make_client(**overrides: object) -> TestClient:
    return TestClient(create_app(Settings(neo4j_password=PASSWORD, **overrides)))


def test_ready_when_database_answers() -> None:
    with make_client() as client:
        client.app.state.neo4j_driver = FakeDriver()
        response = client.get("/ready")
    assert response.status_code == 200
    assert response.json() == {"status": "ready", "reason": None}


@pytest.mark.parametrize(
    ("driver", "reason"),
    [
        (FakeDriver(error=ServiceUnavailable("db down")), "unavailable"),
        (FakeDriver(error=AuthError(f"bad credentials {PASSWORD}")), "unavailable"),
        (FakeDriver(error=ConnectionRefusedError()), "unavailable"),
        (FakeDriver(delay=5), "timeout"),
    ],
    ids=["service-unavailable", "auth-error", "os-error", "timeout"],
)
def test_ready_returns_503_on_database_failure(
    driver: FakeDriver, reason: str, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.WARNING)
    with make_client(neo4j_timeout_seconds=0.05) as client:
        client.app.state.neo4j_driver = driver
        response = client.get("/ready")

    assert response.status_code == 503
    assert response.json() == {"status": "unavailable", "reason": reason}
    assert PASSWORD not in response.text
    assert PASSWORD not in caplog.text


def test_ready_returns_503_when_password_not_configured() -> None:
    with TestClient(create_app(Settings())) as client:
        response = client.get("/ready")
    assert response.status_code == 503
    assert response.json() == {"status": "unavailable", "reason": "not_configured"}


def test_ready_returns_503_for_unreachable_server() -> None:
    # Real driver, nothing listening: exercises the genuine connection-error path.
    with make_client(neo4j_uri="bolt://127.0.0.1:1", neo4j_timeout_seconds=2) as client:
        response = client.get("/ready")
    assert response.status_code == 503
    assert response.json()["reason"] in {"unavailable", "timeout"}


def test_health_is_independent_of_database() -> None:
    with make_client(neo4j_uri="bolt://127.0.0.1:1") as client:
        client.app.state.neo4j_driver = FakeDriver(error=ServiceUnavailable("db down"))
        assert client.get("/health").json() == {"status": "ok"}
        assert client.get("/ready").status_code == 503


def test_driver_is_closed_on_shutdown() -> None:
    driver = FakeDriver()
    with make_client() as client:
        client.app.state.neo4j_driver = driver
    assert driver.closed
