import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from neo4j.exceptions import DriverError, Neo4jError

from document_intelligence import health, uploads
from document_intelligence.config import Settings
from document_intelligence.database import create_driver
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
        if settings.storage_dir.is_dir():
            remove_stale_parts(settings.storage_dir)
        try:
            yield
        finally:
            if app.state.neo4j_driver is not None:
                await app.state.neo4j_driver.close()
            logger.info("Document Intelligence API stopped")

    app = FastAPI(title="Document Intelligence Graph", lifespan=lifespan)
    app.include_router(health.router)
    app.include_router(uploads.router)
    app.add_middleware(uploads.UploadSizeLimit)

    @app.exception_handler(DriverError)
    @app.exception_handler(Neo4jError)
    async def database_unavailable(request: Request, error: Exception) -> JSONResponse:
        # Type only: messages can echo connection details.
        logger.warning("Database error on %s: %s", request.url.path, type(error).__name__)
        return JSONResponse({"detail": "The database is unavailable."}, status_code=503)

    return app
