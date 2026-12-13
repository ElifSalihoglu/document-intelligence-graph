import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI

from document_intelligence import health
from document_intelligence.config import Settings

logger = logging.getLogger(__name__)


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or Settings()
    logging.basicConfig(
        level=settings.log_level,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        logger.info("Document Intelligence API starting (log level %s)", settings.log_level)
        yield
        logger.info("Document Intelligence API stopped")

    app = FastAPI(title="Document Intelligence Graph", lifespan=lifespan)
    app.include_router(health.router)
    return app
