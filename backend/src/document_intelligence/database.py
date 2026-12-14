import asyncio
import logging
from typing import Literal

from neo4j import AsyncDriver, AsyncGraphDatabase
from neo4j.exceptions import DriverError, Neo4jError

from document_intelligence.config import Settings

logger = logging.getLogger(__name__)

Unavailable = Literal["not_configured", "timeout", "unavailable"]

# The driver enforces its own connect/acquisition timeouts and releases its sockets when
# they fire. Cancelling verify_connectivity() mid-connect leaks the in-flight socket
# (observed with neo4j 6.4.1), so the outer limit is only a backstop that must fire later.
_BACKSTOP_GRACE_SECONDS = 1.0


def create_driver(settings: Settings) -> AsyncDriver | None:
    """Create the Neo4j driver. It connects lazily, so this never touches the network."""
    if settings.neo4j_password is None:
        return None
    return AsyncGraphDatabase.driver(
        settings.neo4j_uri,
        auth=(settings.neo4j_user, settings.neo4j_password.get_secret_value()),
        connection_timeout=settings.neo4j_timeout_seconds,
        connection_acquisition_timeout=settings.neo4j_timeout_seconds,
        # The driver retries transient failures, including an unreachable server, for 30 s by
        # default. Bound it like the connection itself so an outage is a quick 503.
        max_transaction_retry_time=settings.neo4j_timeout_seconds,
    )


async def check_database(driver: AsyncDriver | None, timeout: float) -> Unavailable | None:
    """Return None when Neo4j answers, otherwise a coarse reason. Never raises."""
    if driver is None:
        return "not_configured"
    try:
        async with asyncio.timeout(timeout + _BACKSTOP_GRACE_SECONDS):
            await driver.verify_connectivity()
    except TimeoutError:
        logger.warning("Neo4j readiness check timed out after %.1fs", timeout)
        return "timeout"
    except (DriverError, Neo4jError, OSError) as error:
        # Log the exception type only: messages can echo connection details.
        logger.warning("Neo4j readiness check failed: %s", type(error).__name__)
        return "unavailable"
    return None
