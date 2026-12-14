"""What this server can do right now, so a client does not have to find out by failing."""

from typing import Literal

from fastapi import APIRouter, Request
from pydantic import BaseModel

router = APIRouter(tags=["capabilities"])


class ExtractionCapability(BaseModel):
    available: bool
    # Why not, without naming any setting's value: never a key, model name or URI.
    reason: Literal["database_not_configured", "model_not_configured"] | None = None


class Capabilities(BaseModel):
    extraction: ExtractionCapability


@router.get("/capabilities")
def capabilities(request: Request) -> Capabilities:
    """Whether extraction can be started. Only booleans and a reason code; no secrets."""
    if request.app.state.extraction_service is not None:
        return Capabilities(extraction=ExtractionCapability(available=True))
    reason = (
        "database_not_configured"
        if request.app.state.neo4j_driver is None
        else "model_not_configured"
    )
    return Capabilities(extraction=ExtractionCapability(available=False, reason=reason))
