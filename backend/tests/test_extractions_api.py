import asyncio
import time
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

import pytest
from extraction_fakes import FakeExtractionRepository, FakeExtractor, make_service
from fastapi.testclient import TestClient
from test_guardrails import claim, extraction_for, load, make_pdf, pdf_lines
from test_uploads import FakeRepository

from document_intelligence.config import Settings
from document_intelligence.document_extractor import ExtractionError, ExtractionErrorKind
from document_intelligence.extractions import get_extraction_repository, get_extraction_service
from document_intelligence.main import create_app
from document_intelligence.upload_repository import UploadedFile
from document_intelligence.uploads import get_repository

DOC, PDF = load("01_normal_match", "invoice")


class Env:
    def __init__(self, tmp_path: Path, extractor: FakeExtractor, max_concurrency: int = 2) -> None:
        self.uploads = FakeRepository()
        self.service, self.repository = make_service(
            tmp_path, extractor, FakeExtractionRepository(max_attempts=2),
            max_concurrency,
        )  # fmt: skip
        self.extractor = extractor
        self.dir = tmp_path

    def add(self, pdf: bytes = PDF) -> str:
        file_id = uuid4()
        (self.dir / f"{file_id}.pdf").write_bytes(pdf)
        self.repository.documents.add(file_id)
        self.uploads.files[file_id] = UploadedFile(
            id=file_id, filename="invoice.pdf", size_bytes=len(pdf), page_count=1,
            sha256=file_id.hex, uploaded_at=datetime.now(UTC),
        )  # fmt: skip
        return str(file_id)


@contextmanager
def client_for(env: Env, configured: bool = True) -> Iterator[TestClient]:
    app = create_app(Settings(storage_dir=env.dir))
    app.dependency_overrides[get_repository] = lambda: env.uploads
    app.dependency_overrides[get_extraction_repository] = lambda: env.repository
    if configured:
        app.dependency_overrides[get_extraction_service] = lambda: env.service
    with TestClient(app, raise_server_exceptions=False) as client:
        yield client


@pytest.fixture
def env(tmp_path: Path) -> Env:
    return Env(tmp_path, FakeExtractor(extraction_for(DOC, pdf_lines(PDF))))


@pytest.fixture
def client(env: Env) -> Iterator[TestClient]:
    with client_for(env) as client:
        yield client


def wait_for_result(client: TestClient, file_id: str) -> dict:
    for _ in range(200):
        body = client.get(f"/documents/{file_id}/extraction").json()
        if body["status"] != "processing":
            return body
        time.sleep(0.02)
    raise AssertionError("the extraction did not finish")


def test_extract_returns_202_then_the_result_is_read_with_get(client, env) -> None:
    file_id = env.add()

    started = client.post(f"/documents/{file_id}/extract")
    body = wait_for_result(client, file_id)

    assert started.status_code == 202 and started.json()["status"] == "processing"
    assert body["status"] == "completed" and body["decision"] == "accepted"
    assert body["model"] == "test-model-2026" and body["usage"]["total_tokens"] == 1500
    assert body["guardrails"]["verified_document"]["document_number"] == DOC.document_number
    assert body["attempt"] == 1 and body["error"] is None


def test_repeating_the_call_does_not_pay_again_and_force_does(client, env) -> None:
    file_id = env.add()
    client.post(f"/documents/{file_id}/extract")
    wait_for_result(client, file_id)

    again = client.post(f"/documents/{file_id}/extract")
    forced = client.post(f"/documents/{file_id}/extract?force=true")
    wait_for_result(client, file_id)

    assert again.status_code == 200 and again.json()["attempt"] == 1
    assert forced.status_code == 202 and forced.json()["attempt"] == 2
    assert env.extractor.calls == 2


def test_rejected_result_is_served_as_completed_but_untrusted(tmp_path) -> None:
    extracted = extraction_for(DOC, pdf_lines(PDF))
    extracted.line_items[0].quantity = claim("20", "WS-2010 Imaginary part 20 0.04 0.80")
    env = Env(tmp_path, FakeExtractor(extracted))
    with client_for(env) as client:
        file_id = env.add()

        client.post(f"/documents/{file_id}/extract")
        body = wait_for_result(client, file_id)

        assert (body["status"], body["decision"]) == ("completed", "rejected")
        assert body["guardrails"]["verified_document"] is None
        assert body["guardrails"]["review_candidate"] is None


def test_failed_runs_report_a_safe_error_and_retries_are_bounded(tmp_path) -> None:
    error = ExtractionError(ExtractionErrorKind.API_ERROR, "The service returned HTTP 500.")
    env = Env(tmp_path, FakeExtractor(error=error))  # max 2 attempts
    with client_for(env) as client:
        file_id = env.add()

        for _ in range(2):
            client.post(f"/documents/{file_id}/extract")
            body = wait_for_result(client, file_id)
        refused = client.post(f"/documents/{file_id}/extract")

        assert body["status"] == "failed" and body["error"]["kind"] == "api_error"
        assert body["decision"] is None and body["attempt"] == 2
        assert refused.status_code == 409
        assert client.post(f"/documents/{file_id}/extract?force=true").status_code == 202


def test_precheck_refusal_is_skipped_without_a_model_call(tmp_path) -> None:
    env = Env(tmp_path, FakeExtractor(extraction_for(DOC, pdf_lines(PDF))))
    with client_for(env) as client:
        file_id = env.add(make_pdf([]))

        client.post(f"/documents/{file_id}/extract")
        body = wait_for_result(client, file_id)

        assert body["status"] == "skipped" and body["decision"] == "requires_review"
        assert env.extractor.calls == 0 and body["precheck"]


def test_too_many_running_extractions_get_429(tmp_path) -> None:
    gate = asyncio.Event()
    env = Env(tmp_path, FakeExtractor(extraction_for(DOC, pdf_lines(PDF)), gate=gate), 1)
    with client_for(env) as client:
        first, second = env.add(), env.add()

        assert client.post(f"/documents/{first}/extract").status_code == 202
        busy = client.post(f"/documents/{second}/extract")

        assert busy.status_code == 429 and busy.headers["retry-after"] == "30"
        client.portal.call(gate.set)  # release the first run so the app can shut down cleanly


def test_unknown_and_unextracted_documents(client, env) -> None:
    assert client.post(f"/documents/{uuid4()}/extract").status_code == 404
    assert client.get(f"/documents/{uuid4()}/extraction").status_code == 404
    file_id = env.add()
    assert client.get(f"/documents/{file_id}/extraction").status_code == 404
    (env.dir / f"{file_id}.pdf").unlink()  # metadata without a file
    assert client.post(f"/documents/{file_id}/extract").status_code == 404


def test_extraction_is_503_when_not_configured(tmp_path) -> None:
    env = Env(tmp_path, FakeExtractor())
    with client_for(env, configured=False) as client:
        file_id = env.add()

        response = client.post(f"/documents/{file_id}/extract")

        assert response.status_code == 503 and "not configured" in response.json()["detail"]
        assert (
            client.get(f"/documents/{file_id}/extraction").status_code == 404
        )  # reading still works
