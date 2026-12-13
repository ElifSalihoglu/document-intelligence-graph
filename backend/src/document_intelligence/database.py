import asyncio
import logging
from typing import Literal

from neo4j import AsyncDriver, AsyncGraphDatabase
from neo4j.exceptions import DriverError, Neo4jError

from document_intelligence.config import Settings

logger = logging.getLogger(__name__)

Unavailable = Literal["not_configured", "timeout", "unavailable"]


def create_driver(settings: Settings) -> AsyncDriver | None:
    """Create the Neo4j driver. It connects lazily, so this never touches the network."""
    if settings.neo4j_password is None:
        return None
    return AsyncGraphDatabase.driver(
        settings.neo4j_uri,
        auth=(settings.neo4j_user, settings.neo4j_password.get_secret_value()),
        connection_timeout=settings.neo4j_timeout_seconds,
        connection_acquisition_timeout=settings.neo4j_timeout_seconds,
    )


async def check_database(driver: AsyncDriver | None, timeout: float) -> Unavailable | None:
    """Return None when Neo4j answers, otherwise a coarse reason. Never raises."""
    if driver is None:
        return "not_configured"
    try:
        async with asyncio.timeout(timeout):
            await driver.verify_connectivity()
    except TimeoutError:
        logger.warning("Neo4j readiness check timed out after %.1fs", timeout)
        return "timeout"
    except (DriverError, Neo4jError, OSError) as error:
        # Log the exception type only: messages can echo connection details.
        logger.warning("Neo4j readiness check failed: %s", type(error).__name__)
        return "unavailable"
    return None
