"""Endpoints that start and read the extraction of an uploaded document."""

import logging
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from fastapi.responses import JSONResponse

from document_intelligence.extraction_models import ExtractionRecord, ExtractionStatus
from document_intelligence.extraction_repository import ExtractionRepository
from document_intelligence.extraction_service import ExtractionService, ServiceBusy
from document_intelligence.pdf_files import file_path
from document_intelligence.upload_repository import UploadRepository
from document_intelligence.uploads import get_repository

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/documents", tags=["extraction"])

Uploads = Annotated[UploadRepository, Depends(get_repository)]


def get_extraction_repository(request: Request) -> ExtractionRepository:
    repository = request.app.state.extractions
    if repository is None:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "Database is not configured.")
    return repository


def get_extraction_service(request: Request) -> ExtractionService:
    service = request.app.state.extraction_service
    if service is None:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "Extraction is not configured.")
    return service


Repository = Annotated[ExtractionRepository, Depends(get_extraction_repository)]
Service = Annotated[ExtractionService, Depends(get_extraction_service)]


@router.post(
    "/{file_id}/extract",
    response_model=ExtractionRecord,
    responses={
        200: {"description": "Already extracted; nothing was started (use `force` to redo)."},
        202: {"description": "A run was started, or the one in progress is returned."},
        409: {"description": "Automatic retries are used up; `force=true` runs it again."},
        429: {"description": "Too many extractions are running."},
    },
)
async def extract_document(
    file_id: UUID,
    request: Request,
    response: Response,
    uploads: Uploads,
    service: Service,
    force: bool = False,
) -> ExtractionRecord | JSONResponse:
    """Start the extraction (a paid model call) and return at once; poll the GET endpoint.

    Repeating the call is safe: a run in progress is joined, a finished one is returned. A
    failed or stale run is retried automatically a bounded number of times.
    """
    path = file_path(request.app.state.settings.storage_dir, file_id)
    if await uploads.get(file_id) is None or not path.is_file():
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Document not found.")
    try:
        outcome, record = await service.start(file_id, force)
    except ServiceBusy:
        return JSONResponse(
            {"detail": "Too many extractions are running; try again shortly."},
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            headers={"Retry-After": "30"},
        )
    if outcome == "no_document":  # deleted between the check and the claim
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Document not found.")
    if outcome == "retry_limit":
        return JSONResponse(
            {"detail": "Automatic retries are used up; repeat with force=true to run it again."},
            status_code=status.HTTP_409_CONFLICT,
        )
    assert record is not None
    response.status_code = (
        status.HTTP_202_ACCEPTED
        if record.status is ExtractionStatus.PROCESSING
        else status.HTTP_200_OK
    )
    return record


@router.get("/{file_id}/extraction", response_model=ExtractionRecord)
async def get_extraction(file_id: UUID, repository: Repository) -> ExtractionRecord:
    """The run's status and the guardrail decision. Only ``decision: accepted`` is trustworthy;
    ``claims`` are the model's raw, unverified output."""
    record = await repository.get(file_id)
    if record is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No extraction for this document.")
    return record
