"""Upload endpoints against a real Neo4j and a real storage directory (see test_neo4j.py)."""

from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr

from document_intelligence.config import ENV_FILE, Settings
from document_intelligence.main import create_app

pytestmark = pytest.mark.integration

SAMPLES = Path(__file__).resolve().parents[3] / "data" / "samples"
INVOICE = (SAMPLES / "02_over_invoicing" / "invoice.pdf").read_bytes()


def unique_pdf() -> bytes:
    """A valid PDF with its own SHA-256, so tests never collide with stored data."""
    return INVOICE + b"% " + uuid4().hex.encode() + b"\n"


def post(client: TestClient, content: bytes):
    return client.post("/documents", files={"file": ("invoice.pdf", content, "application/pdf")})


@pytest.fixture
def settings(tmp_path: Path) -> Settings:
    real = Settings(_env_file=ENV_FILE)
    if real.neo4j_password is None:
        pytest.skip("NEO4J_PASSWORD is not configured")
    return real.model_copy(update={"storage_dir": tmp_path / "uploads"})


@pytest.fixture
def client(settings: Settings) -> Iterator[TestClient]:
    created: list[str] = []
    with TestClient(create_app(settings)) as client:
        original = client.post

        def tracking_post(*args, **kwargs):
            response = original(*args, **kwargs)
            if response.status_code == 201:
                created.append(response.json()["id"])
            return response

        client.post = tracking_post  # type: ignore[method-assign]
        yield client
        for file_id in created:  # leave any pre-existing data untouched
            client.delete(f"/documents/{file_id}")


def stored(settings: Settings) -> list[str]:
    return sorted(p.name for p in settings.storage_dir.glob("*"))


def test_lifecycle_with_a_real_database(client: TestClient, settings: Settings) -> None:
    content = unique_pdf()

    created = post(client, content)

    assert created.status_code == 201
    body = created.json()
    assert body["page_count"] == 1
    assert stored(settings) == [f"{body['id']}.pdf"]
    assert {**body, "extraction": None} in client.get("/documents").json()
    assert client.get(f"/documents/{body['id']}/file").content == content
    assert post(client, content).status_code == 409

    assert client.delete(f"/documents/{body['id']}").status_code == 204
    assert stored(settings) == []
    assert {**body, "extraction": None} not in client.get("/documents").json()
    assert post(client, content).status_code == 201  # deleted content can be uploaded again


def test_concurrent_identical_uploads_store_exactly_one(
    client: TestClient, settings: Settings
) -> None:
    content = unique_pdf()

    with ThreadPoolExecutor(max_workers=8) as pool:
        responses = list(pool.map(lambda _: post(client, content), range(8)))

    assert sorted(r.status_code for r in responses) == [201] + [409] * 7
    winner = next(r.json() for r in responses if r.status_code == 201)
    assert {r.json()["existing_id"] for r in responses if r.status_code == 409} == {winner["id"]}
    assert stored(settings) == [f"{winner['id']}.pdf"]  # losers cleaned up their files
    assert [d for d in client.get("/documents").json() if d["sha256"] == winner["sha256"]] == [
        {**winner, "extraction": None}
    ]


def test_uploads_survive_an_application_restart(client: TestClient, settings: Settings) -> None:
    content = unique_pdf()
    body = post(client, content).json()

    with TestClient(create_app(settings)) as restarted:
        assert {**body, "extraction": None} in restarted.get("/documents").json()
        assert restarted.get(f"/documents/{body['id']}/file").content == content


def test_database_failure_leaves_no_file_behind(settings: Settings) -> None:
    broken = settings.model_copy(update={"neo4j_password": SecretStr("definitely-wrong")})

    with TestClient(create_app(broken)) as client:
        response = post(client, unique_pdf())

    assert response.status_code == 503
    assert "definitely-wrong" not in response.text
    assert stored(settings) == []
