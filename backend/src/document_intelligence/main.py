import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from neo4j.exceptions import DriverError, Neo4jError

from document_intelligence import capabilities, extractions, health, uploads
from document_intelligence.config import Settings
from document_intelligence.database import create_driver
from document_intelligence.document_extractor import create_extractor
from document_intelligence.extraction_repository import ExtractionRepository
from document_intelligence.extraction_service import ExtractionService
from document_intelligence.guardrails import GuardrailEngine, GuardrailLimits
from document_intelligence.pdf_files import remove_stale_parts
from document_intelligence.upload_repository import UploadRepository

logger = logging.getLogger(__name__)


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or Settings()
    logging.basicConfig(
        level=settings.log_level,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        logger.info("Document Intelligence API starting (log level %s)", settings.log_level)
        app.state.settings = settings
        app.state.neo4j_driver = create_driver(settings)
        app.state.uploads = (
            UploadRepository(app.state.neo4j_driver) if app.state.neo4j_driver else None
        )
        app.state.extractions = None
        app.state.extraction_service = None
        extractor = create_extractor(settings)
        if app.state.neo4j_driver is not None:
            repository = ExtractionRepository(
                app.state.neo4j_driver, settings.extraction_max_attempts
            )
            app.state.extractions = repository
            if extractor is not None:
                app.state.extraction_service = ExtractionService(
                    extractor,
                    GuardrailEngine(
                        GuardrailLimits(
                            parse_timeout_seconds=settings.pdf_parse_timeout_seconds,
                            isolate_parsing=settings.isolate_pdf_parsing,
                        )
                    ),
                    repository,
                    settings.storage_dir,
                    settings.openai_total_timeout_seconds,
                    settings.extraction_max_concurrency,
                )
        if app.state.extraction_service is not None:
            logger.info("Extraction enabled (model %s)", settings.openai_model)
        else:
            logger.info("Extraction disabled (needs OPENAI_API_KEY, OPENAI_MODEL and Neo4j)")
        if settings.storage_dir.is_dir():
            remove_stale_parts(settings.storage_dir)
        try:
            yield
        finally:
            if app.state.extraction_service is not None:
                await app.state.extraction_service.shutdown()  # before the driver closes
            if app.state.neo4j_driver is not None:
                await app.state.neo4j_driver.close()
            logger.info("Document Intelligence API stopped")

    app = FastAPI(title="Document Intelligence Graph", lifespan=lifespan)
    app.include_router(health.router)
    app.include_router(capabilities.router)
    app.include_router(uploads.router)
    app.include_router(extractions.router)
    app.add_middleware(uploads.UploadSizeLimit)

    @app.exception_handler(DriverError)
    @app.exception_handler(Neo4jError)
    async def database_unavailable(request: Request, error: Exception) -> JSONResponse:
        # Type only: messages can echo connection details.
        logger.warning("Database error on %s: %s", request.url.path, type(error).__name__)
        return JSONResponse({"detail": "The database is unavailable."}, status_code=503)

    return app
