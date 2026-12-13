import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI

from document_intelligence import health
from document_intelligence.config import Settings
from document_intelligence.database import create_driver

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
        try:
            yield
        finally:
            if app.state.neo4j_driver is not None:
                await app.state.neo4j_driver.close()
            logger.info("Document Intelligence API stopped")

    app = FastAPI(title="Document Intelligence Graph", lifespan=lifespan)
    app.include_router(health.router)
    return app
