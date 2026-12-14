"""Child-process isolation (also for uploads) and fast failure when Neo4j is unreachable."""

import io
import time
from pathlib import Path
from uuid import uuid4

import isolation_targets as targets
import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr
from pypdf import PdfWriter
from test_guardrails import load, make_pdf

from document_intelligence import pdf_files
from document_intelligence.config import Settings
from document_intelligence.extractions import get_extraction_service
from document_intelligence.isolation import ChildFailed, ChildTimeout, run_in_child
from document_intelligence.main import create_app
from document_intelligence.pdf_files import UploadRejected, _validate

PDF = load("01_normal_match", "invoice")[1]


def test_a_child_returns_its_result_and_is_killed_or_reported_otherwise() -> None:
    assert run_in_child(targets.double, (21,), 20) == 42
    started = time.perf_counter()
    with pytest.raises(ChildTimeout):
        run_in_child(targets.sleep_forever, (), 1)
    assert time.perf_counter() - started < 10  # killed, not waited for
    for target in (targets.raise_error, targets.die):
        with pytest.raises(ChildFailed):
            run_in_child(target, (), 20)


@pytest.fixture
def pdf_path(tmp_path: Path) -> Path:
    path = tmp_path / "x.pdf"
    path.write_bytes(PDF)
    return path


def test_upload_validation_parses_in_a_child_process(pdf_path: Path) -> None:
    assert _validate(pdf_path, 20, isolate=True) == 1


def test_isolated_upload_validation_keeps_its_rejections(tmp_path: Path) -> None:
    writer = PdfWriter()
    writer.add_blank_page(100, 100)
    writer.encrypt("secret")
    encrypted = io.BytesIO()
    writer.write(encrypted)
    path = tmp_path / "e.pdf"
    path.write_bytes(encrypted.getvalue())
    broken = tmp_path / "b.pdf"
    broken.write_bytes(b"%PDF-1.7\nnot really\n%%EOF\n")

    with pytest.raises(UploadRejected, match="Encrypted"):
        _validate(path, 20, isolate=True)
    with pytest.raises(UploadRejected, match="corrupt"):
        _validate(broken, 20, isolate=True)


@pytest.mark.parametrize(
    ("target", "message"),
    [(targets.sleep_forever, "too long"), (targets.die, "corrupt")],
)
def test_a_hostile_upload_cannot_hang_or_kill_the_backend(
    target, message: str, pdf_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(pdf_files, "_parse", target)

    started = time.perf_counter()
    with pytest.raises(UploadRejected, match=message) as raised:
        _validate(pdf_path, 1, isolate=True)

    assert raised.value.status_code == 422 and time.perf_counter() - started < 10


def test_the_upload_endpoint_uses_the_isolation_settings(tmp_path: Path) -> None:
    app = create_app(Settings(storage_dir=tmp_path, isolate_pdf_parsing=True))
    from test_uploads import FakeRepository

    from document_intelligence.uploads import get_repository

    app.dependency_overrides[get_repository] = lambda: FakeRepository()
    with TestClient(app) as client:
        ok = client.post("/documents", files={"file": ("a.pdf", PDF, "application/pdf")})
        text_less = make_pdf([])
        also_ok = client.post("/documents", files={"file": ("b.pdf", text_less, "application/pdf")})

    assert ok.status_code == 201 and ok.json()["page_count"] == 1
    assert also_ok.status_code == 201  # the guardrails, not the upload, judge the text layer


def test_neo4j_outage_gives_a_quick_503_on_every_extraction_endpoint(tmp_path: Path) -> None:
    from extraction_fakes import FakeExtractor, make_service

    settings = Settings(
        storage_dir=tmp_path,
        neo4j_uri="bolt://127.0.0.1:1",  # nothing listens there
        neo4j_password=SecretStr("x"),
        neo4j_timeout_seconds=1,
    )
    app = create_app(settings)
    service, _ = make_service(tmp_path, FakeExtractor())
    app.dependency_overrides[get_extraction_service] = lambda: service
    file_id = uuid4()
    (tmp_path / f"{file_id}.pdf").write_bytes(PDF)

    with TestClient(app, raise_server_exceptions=False) as client:
        calls = [
            lambda: client.get(f"/documents/{file_id}/extraction"),
            lambda: client.post(f"/documents/{file_id}/extract"),
            lambda: client.post("/documents", files={"file": ("a.pdf", PDF, "application/pdf")}),
        ]
        for call in calls:
            started = time.perf_counter()
            response = call()
            elapsed = time.perf_counter() - started
            assert response.status_code == 503
            assert response.json() == {"detail": "The database is unavailable."}
            assert elapsed < 8  # was ~30 s of driver retries before the bound
