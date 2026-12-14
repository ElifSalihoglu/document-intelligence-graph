import logging
from datetime import UTC, datetime
from typing import Annotated
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, HTTPException, Request, UploadFile, status
from fastapi.responses import FileResponse, JSONResponse
from starlette.datastructures import Headers
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from document_intelligence.pdf_files import display_name, file_path, store_pdf
from document_intelligence.upload_repository import (
    DocumentSummary,
    UploadedFile,
    UploadRepository,
)

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/documents", tags=["documents"])

# Multipart framing around the file; bounds what the early Content-Length check allows.
_MULTIPART_OVERHEAD_BYTES = 64 * 1024


class UploadSizeLimit:
    """Cap the real size of an upload request body, whatever Content-Length says.

    A declared size over the limit is refused immediately. Otherwise the bytes actually
    received are counted, so a missing (chunked) or understated Content-Length cannot get
    past it. The exact file limit is still enforced while the file is stored.
    """

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or scope["method"] != "POST" or scope["path"] != "/documents":
            await self.app(scope, receive, send)
            return
        limit = scope["app"].state.settings.max_upload_bytes + _MULTIPART_OVERHEAD_BYTES
        declared = Headers(scope=scope).get("content-length", "")
        received = 0
        exceeded = declared.isdigit() and int(declared) > limit

        async def counting_receive() -> Message:
            nonlocal received, exceeded
            if exceeded:
                return {"type": "http.disconnect"}
            message = await receive()
            if message["type"] == "http.request":
                received += len(message.get("body", b""))
                if received > limit:
                    exceeded = True
                    return {"type": "http.disconnect"}
            return message

        async def guarded_send(message: Message) -> None:
            if not exceeded:  # the application's own reply to a cut-off body is meaningless
                await send(message)

        if not exceeded:
            try:
                await self.app(scope, counting_receive, guarded_send)
            except Exception:
                if not exceeded:
                    raise
        if exceeded:
            response = JSONResponse({"detail": "The upload is too large."}, status_code=413)
            await response(scope, receive, send)


def get_repository(request: Request) -> UploadRepository:
    repository = request.app.state.uploads
    if repository is None:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "Database is not configured.")
    return repository


Repository = Annotated[UploadRepository, Depends(get_repository)]


@router.post(
    "",
    status_code=status.HTTP_201_CREATED,
    response_model=UploadedFile,
    responses={
        409: {"description": "The same file is already stored; `existing_id` identifies it."}
    },
)
async def upload_document(
    request: Request, file: UploadFile, repository: Repository
) -> UploadedFile | JSONResponse:
    settings = request.app.state.settings
    file_id = uuid4()
    stored = await store_pdf(
        file,
        settings.storage_dir,
        file_id,
        settings.max_upload_bytes,
        settings.pdf_parse_timeout_seconds,
        settings.isolate_pdf_parsing,
    )
    try:
        record, created = await repository.create_or_get(
            UploadedFile(
                id=file_id,
                filename=display_name(file.filename),
                size_bytes=stored.size_bytes,
                page_count=stored.page_count,
                sha256=stored.sha256,
                uploaded_at=datetime.now(UTC),
            )
        )
    except Exception:
        # Not stored, so the file must not stay. Cancellation is deliberately excluded: the
        # commit may have happened, and a stray file is harmless while metadata that points
        # at a missing file would not be.
        stored.path.unlink(missing_ok=True)
        raise
    if not created:
        stored.path.unlink(missing_ok=True)
        return JSONResponse(
            {"detail": "This file has already been uploaded.", "existing_id": str(record.id)},
            status_code=status.HTTP_409_CONFLICT,
        )
    return record


@router.get("")
async def list_documents(repository: Repository) -> list[DocumentSummary]:
    """Every document with the light view of its extraction, from a single query."""
    return await repository.list_documents()


@router.get("/{file_id}")
async def get_document(file_id: UUID, repository: Repository) -> DocumentSummary:
    document = await repository.get_document(file_id)
    if document is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Document not found.")
    return document


@router.get("/{file_id}/file", response_class=FileResponse)
async def view_document(file_id: UUID, request: Request, repository: Repository) -> FileResponse:
    record = await repository.get(file_id)
    path = file_path(request.app.state.settings.storage_dir, file_id)
    if record is None or not path.is_file():
        if record is not None:
            logger.error("Stored file for document %s is missing", file_id)
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Document not found.")
    return FileResponse(
        path,
        media_type="application/pdf",
        filename=record.filename,
        content_disposition_type="inline",
        headers={
            "X-Content-Type-Options": "nosniff",
            "Cache-Control": "private, no-store",
            "Referrer-Policy": "no-referrer",
            "X-Frame-Options": "SAMEORIGIN",
        },
    )


@router.delete("/{file_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_document(file_id: UUID, request: Request, repository: Repository) -> None:
    if not await repository.delete(file_id):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Document not found.")
    if service := request.app.state.extraction_service:
        service.cancel(file_id)  # its record is gone; do not keep paying for the run
    try:
        file_path(request.app.state.settings.storage_dir, file_id).unlink(missing_ok=True)
    except OSError:
        # The metadata is already gone; a leftover file is harmless and must not fail the call.
        logger.exception("Could not delete the stored file of document %s", file_id)
