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


def make_client(
    monkeypatch: pytest.MonkeyPatch, driver: FakeDriver | None = None, **overrides: object
) -> TestClient:
    """Build a client. With `driver`, the app's driver factory returns the fake, so no real
    driver is created and orphaned. Without it, the real driver is used."""
    if driver is not None:
        monkeypatch.setattr("document_intelligence.main.create_driver", lambda _settings: driver)
    return TestClient(create_app(Settings(neo4j_password=PASSWORD, **overrides)))


def test_ready_when_database_answers(monkeypatch: pytest.MonkeyPatch) -> None:
    with make_client(monkeypatch, FakeDriver()) as client:
        response = client.get("/ready")
    assert response.status_code == 200
    assert response.json() == {"status": "ready", "reason": None}


@pytest.mark.parametrize(
    ("driver", "reason"),
    [
        (FakeDriver(error=ServiceUnavailable("db down")), "unavailable"),
        (FakeDriver(error=AuthError(f"bad credentials {PASSWORD}")), "unavailable"),
        (FakeDriver(error=ConnectionRefusedError()), "unavailable"),
        (FakeDriver(delay=60), "timeout"),
    ],
    ids=["service-unavailable", "auth-error", "os-error", "timeout"],
)
def test_ready_returns_503_on_database_failure(
    monkeypatch: pytest.MonkeyPatch,
    driver: FakeDriver,
    reason: str,
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.WARNING)
    with make_client(monkeypatch, driver, neo4j_timeout_seconds=0.05) as client:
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


def test_ready_returns_503_for_unreachable_server(monkeypatch: pytest.MonkeyPatch) -> None:
    # Real driver, nothing listening: exercises the genuine connection-error path.
    with make_client(
        monkeypatch, neo4j_uri="bolt://127.0.0.1:1", neo4j_timeout_seconds=2
    ) as client:
        response = client.get("/ready")
    assert response.status_code == 503
    assert response.json() == {"status": "unavailable", "reason": "unavailable"}


def test_health_is_independent_of_database(monkeypatch: pytest.MonkeyPatch) -> None:
    with make_client(monkeypatch, FakeDriver(error=ServiceUnavailable("db down"))) as client:
        assert client.get("/health").json() == {"status": "ok"}
        assert client.get("/ready").status_code == 503


def test_driver_is_closed_on_shutdown(monkeypatch: pytest.MonkeyPatch) -> None:
    driver = FakeDriver()
    with make_client(monkeypatch, driver):
        assert not driver.closed
    assert driver.closed
