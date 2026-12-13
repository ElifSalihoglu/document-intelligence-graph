from typing import Literal

from fastapi import APIRouter, Request, Response, status
from pydantic import BaseModel

from document_intelligence.database import check_database

router = APIRouter(tags=["health"])


class HealthResponse(BaseModel):
    status: Literal["ok"]


class ReadyResponse(BaseModel):
    status: Literal["ready", "unavailable"]
    reason: Literal["not_configured", "timeout", "unavailable"] | None = None


@router.get("/health")
def health() -> HealthResponse:
    """Liveness: the process is up. Deliberately independent of every external service."""
    return HealthResponse(status="ok")


@router.get("/ready", responses={503: {"model": ReadyResponse}})
async def ready(request: Request, response: Response) -> ReadyResponse:
    """Readiness: dependencies (Neo4j) are reachable."""
    reason = await check_database(
        request.app.state.neo4j_driver, request.app.state.settings.neo4j_timeout_seconds
    )
    if reason is None:
        return ReadyResponse(status="ready")
    response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
    return ReadyResponse(status="unavailable", reason=reason)
