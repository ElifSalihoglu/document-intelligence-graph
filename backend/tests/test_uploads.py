from __future__ import annotations  # the fake below has a method called list

import io
import logging
from collections.abc import Iterator
from pathlib import Path
from uuid import UUID

import pytest
from fastapi.testclient import TestClient
from pypdf import PdfReader, PdfWriter

from document_intelligence.config import Settings
from document_intelligence.extraction_models import ExtractionSummary
from document_intelligence.main import create_app
from document_intelligence.pdf_files import PART_SUFFIX, display_name
from document_intelligence.upload_repository import DocumentSummary, UploadedFile
from document_intelligence.uploads import get_repository

SAMPLES = Path(__file__).resolve().parents[2] / "data" / "samples"
INVOICE = (SAMPLES / "01_normal_match" / "invoice.pdf").read_bytes()
DELIVERY_NOTE = (SAMPLES / "01_normal_match" / "delivery_note.pdf").read_bytes()
MAX_BYTES = 10_000


class FakeRepository:
    """In-memory stand-in for the Neo4j-backed repository (the external boundary)."""

    def __init__(self) -> None:
        self.files: dict[UUID, UploadedFile] = {}
        self.fail = False
        self.summaries: dict[UUID, ExtractionSummary] = {}  # extraction state per file

    async def create_or_get(self, file: UploadedFile) -> tuple[UploadedFile, bool]:
        if self.fail:
            raise RuntimeError("database exploded")
        for existing in self.files.values():
            if existing.sha256 == file.sha256:
                return existing, False
        self.files[file.id] = file
        return file, True

    async def list(self) -> list[UploadedFile]:
        return sorted(self.files.values(), key=lambda f: f.uploaded_at, reverse=True)

    async def list_documents(self) -> list[DocumentSummary]:
        return [self._summary(f) for f in await self.list()]

    async def get_document(self, file_id: UUID) -> DocumentSummary | None:
        file = self.files.get(file_id)
        return self._summary(file) if file else None

    def _summary(self, file: UploadedFile) -> DocumentSummary:
        return DocumentSummary(**file.model_dump(), extraction=self.summaries.get(file.id))

    async def get(self, file_id: UUID) -> UploadedFile | None:
        return self.files.get(file_id)

    async def delete(self, file_id: UUID) -> bool:
        return self.files.pop(file_id, None) is not None


@pytest.fixture
def repository() -> FakeRepository:
    return FakeRepository()


@pytest.fixture
def storage(tmp_path: Path) -> Path:
    return tmp_path / "uploads"


@pytest.fixture
def client(repository: FakeRepository, storage: Path) -> Iterator[TestClient]:
    app = create_app(Settings(storage_dir=storage, max_upload_bytes=MAX_BYTES))
    app.dependency_overrides[get_repository] = lambda: repository
    with TestClient(app, raise_server_exceptions=False) as client:
        yield client


def upload(client: TestClient, content: bytes, name: str = "invoice.pdf"):
    return client.post("/documents", files={"file": (name, content, "application/pdf")})


def stored_files(storage: Path) -> list[Path]:
    return list(storage.iterdir()) if storage.exists() else []


def encrypted_pdf() -> bytes:
    writer = PdfWriter()
    writer.append(PdfReader(io.BytesIO(INVOICE)))
    writer.encrypt("secret", algorithm="RC4-128")
    out = io.BytesIO()
    writer.write(out)
    return out.getvalue()


def test_upload_list_view_and_delete(client: TestClient, storage: Path) -> None:
    response = upload(client, INVOICE)

    assert response.status_code == 201
    body = response.json()
    assert body["filename"] == "invoice.pdf"
    assert body["size_bytes"] == len(INVOICE)
    assert body["page_count"] == 1
    assert len(body["sha256"]) == 64
    assert [p.name for p in stored_files(storage)] == [f"{body['id']}.pdf"]
    assert client.get("/documents").json() == [{**body, "extraction": None}]
    assert client.get(f"/documents/{body['id']}").json() == {**body, "extraction": None}

    view = client.get(f"/documents/{body['id']}/file")
    assert view.status_code == 200
    assert view.content == INVOICE
    assert view.headers["content-type"] == "application/pdf"
    assert view.headers["content-disposition"].startswith("inline")
    assert view.headers["x-content-type-options"] == "nosniff"
    assert view.headers["cache-control"] == "private, no-store"
    assert view.headers["referrer-policy"] == "no-referrer"
    assert view.headers["x-frame-options"] == "SAMEORIGIN"

    assert client.delete(f"/documents/{body['id']}").status_code == 204
    assert stored_files(storage) == []
    assert client.get("/documents").json() == []
    assert client.get(f"/documents/{body['id']}/file").status_code == 404
    assert client.delete(f"/documents/{body['id']}").status_code == 404


def test_listing_is_empty_initially(client: TestClient) -> None:
    assert client.get("/documents").json() == []


@pytest.mark.parametrize(
    ("content", "status_code", "message"),
    [
        (b"", 422, "empty"),
        (b"just some text, not a pdf", 415, "not a PDF"),
        (b"\x89PNG\r\n\x1a\n" + b"0" * 100, 415, "not a PDF"),
        (INVOICE[: len(INVOICE) // 2], 422, "incomplete or corrupt"),  # truncated
        (b"%PDF-1.7\nthis is not a pdf body\n%%EOF\n", 422, "corrupt"),
        (encrypted_pdf(), 422, "Encrypted"),
        (INVOICE + b"0" * MAX_BYTES, 413, "larger than"),  # over the limit, found while storing
        (INVOICE + b"0" * 100_000, 413, "too large"),  # refused from Content-Length alone
    ],
)
def test_invalid_uploads_are_rejected_and_leave_nothing_behind(
    client: TestClient,
    repository: FakeRepository,
    storage: Path,
    content: bytes,
    status_code: int,
    message: str,
) -> None:
    response = upload(client, content)

    assert response.status_code == status_code
    assert message in response.json()["detail"]
    assert stored_files(storage) == []
    assert repository.files == {}


def test_duplicate_content_is_rejected_even_under_another_name(
    client: TestClient, storage: Path
) -> None:
    first = upload(client, INVOICE).json()
    upload(client, DELIVERY_NOTE)

    duplicate = upload(client, INVOICE, name="renamed.pdf")

    assert duplicate.status_code == 409
    assert duplicate.json()["existing_id"] == first["id"]
    assert len(stored_files(storage)) == 2  # the duplicate's file was cleaned up
    assert len(client.get("/documents").json()) == 2


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("../../etc/passwd.pdf", "passwd.pdf"),
        ("..\\..\\windows\\evil.pdf", "evil.pdf"),
        ("/abs/path/a.pdf", "a.pdf"),
    ],
)
def test_client_filename_is_only_a_label(
    client: TestClient, storage: Path, raw: str, expected: str
) -> None:
    body = upload(client, INVOICE, name=raw).json()

    assert body["filename"] == expected
    # Whatever the client sent, the file is stored inside the storage directory by UUID.
    assert [p.name for p in stored_files(storage)] == [f"{body['id']}.pdf"]
    assert (storage / f"{body['id']}.pdf").resolve().parent == storage.resolve()
    assert expected in client.get(f"/documents/{body['id']}/file").headers["content-disposition"]


def test_display_name_strips_control_characters_and_quotes() -> None:
    # HTTP clients percent-encode these, so the sanitiser is exercised directly.
    assert display_name('we"ird\r\nname.pdf') == "we'irdname.pdf"
    assert len(display_name("a" * 1000)) == 255
    assert display_name(None) == display_name("  ") == "document.pdf"


@pytest.mark.parametrize("file_id", ["..%2F..%2Fsecret", "not-a-uuid", "1"])
def test_ids_that_are_not_uuids_never_reach_the_filesystem(
    client: TestClient, file_id: str
) -> None:
    assert client.get(f"/documents/{file_id}/file").status_code in (404, 422)
    assert client.delete(f"/documents/{file_id}").status_code in (404, 422)


def test_database_failure_removes_the_stored_file(
    client: TestClient, repository: FakeRepository, storage: Path
) -> None:
    repository.fail = True

    assert upload(client, INVOICE).status_code == 500
    assert stored_files(storage) == []


def test_view_reports_404_when_the_file_is_missing_from_disk(
    client: TestClient, storage: Path
) -> None:
    body = upload(client, INVOICE).json()
    (storage / f"{body['id']}.pdf").unlink()

    assert client.get(f"/documents/{body['id']}/file").status_code == 404


def test_endpoints_return_503_without_a_database(storage: Path) -> None:
    # No dependency override and no NEO4J_PASSWORD: no repository exists.
    with TestClient(create_app(Settings(storage_dir=storage))) as client:
        assert client.get("/documents").status_code == 503
        assert upload(client, INVOICE).status_code == 503
    assert stored_files(storage) == []


def test_stale_partial_uploads_are_removed_on_startup(repository: FakeRepository, tmp_path: Path):
    storage = tmp_path / "uploads"
    storage.mkdir()
    (storage / f"leftover{PART_SUFFIX}").write_bytes(b"partial")
    (storage / "kept.pdf").write_bytes(INVOICE)

    with TestClient(create_app(Settings(storage_dir=storage))):
        pass

    assert [p.name for p in storage.iterdir()] == ["kept.pdf"]


def multipart_body(content: bytes) -> tuple[bytes, str]:
    boundary = "testboundary"
    head = (
        f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="a.pdf"\r\n'
        "Content-Type: application/pdf\r\n\r\n"
    ).encode()
    return (
        head + content + f"\r\n--{boundary}--\r\n".encode(),
        f"multipart/form-data; boundary={boundary}",
    )


def chunks(body: bytes, size: int = 4096) -> Iterator[bytes]:
    for start in range(0, len(body), size):
        yield body[start : start + size]


@pytest.mark.parametrize("declared", [None, "10"], ids=["no-content-length", "understated"])
def test_real_body_size_is_limited_whatever_content_length_says(
    client: TestClient, repository: FakeRepository, storage: Path, declared: str | None
) -> None:
    body, content_type = multipart_body(INVOICE + b"0" * 200_000)
    headers = {"content-type": content_type}
    if declared is not None:
        headers["content-length"] = declared

    response = client.post("/documents", content=chunks(body), headers=headers)

    assert response.status_code == 413
    assert response.json() == {"detail": "The upload is too large."}
    assert stored_files(storage) == []
    assert repository.files == {}


def test_a_chunked_upload_within_the_limit_is_accepted(client: TestClient) -> None:
    body, content_type = multipart_body(INVOICE)

    response = client.post(
        "/documents", content=chunks(body, 512), headers={"content-type": content_type}
    )

    assert response.status_code == 201


def test_non_ascii_filename_is_encoded_in_content_disposition(client: TestClient) -> None:
    body = upload(client, INVOICE, name="fatura_\u015f.pdf").json()

    header = client.get(f"/documents/{body['id']}/file").headers["content-disposition"]

    assert header.startswith("inline") and "filename*=utf-8''fatura_%C5%9F.pdf" in header


def test_pdf_without_pages_is_rejected(client: TestClient, storage: Path) -> None:
    out = io.BytesIO()
    PdfWriter().write(out)

    response = upload(client, out.getvalue())

    assert response.status_code == 422
    assert "no pages" in response.json()["detail"]
    assert stored_files(storage) == []


def test_delete_succeeds_and_logs_when_the_file_cannot_be_removed(
    client: TestClient,
    repository: FakeRepository,
    storage: Path,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    body = upload(client, INVOICE).json()

    def refuse(self: Path, missing_ok: bool = False) -> None:
        raise PermissionError("locked")

    monkeypatch.setattr(Path, "unlink", refuse)
    with caplog.at_level(logging.ERROR):
        response = client.delete(f"/documents/{body['id']}")
    monkeypatch.undo()

    # The metadata is gone (nothing dangling); only a harmless orphan file remains.
    assert response.status_code == 204
    assert repository.files == {}
    assert [p.name for p in stored_files(storage)] == [f"{body['id']}.pdf"]
    assert "Could not delete the stored file" in caplog.text


def test_database_failure_during_delete_keeps_the_file(
    client: TestClient, repository: FakeRepository, storage: Path, monkeypatch
) -> None:
    body = upload(client, INVOICE).json()

    async def broken(file_id: UUID) -> bool:
        raise RuntimeError("database exploded")

    monkeypatch.setattr(repository, "delete", broken)

    assert client.delete(f"/documents/{body['id']}").status_code == 500
    assert [p.name for p in stored_files(storage)] == [f"{body['id']}.pdf"]
    assert repository.files  # still listed, still viewable
