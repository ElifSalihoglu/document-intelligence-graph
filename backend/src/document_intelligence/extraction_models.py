"""The stored and served extraction of one document.

Two things are deliberately kept apart:

* ``status`` is the lifecycle of the *extraction run*: did the work finish?
* ``decision`` is the guardrail policy's verdict on *what was extracted*: may it be trusted?

A run can be COMPLETED with decision REJECTED. Only ``decision == ACCEPTED`` is graph data.
"""

from datetime import datetime
from enum import StrEnum
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel

from document_intelligence.guardrails import Decision, GuardrailReport, GuardrailResult


class ExtractionStatus(StrEnum):
    PROCESSING = "processing"
    COMPLETED = "completed"  # the model ran and the guardrails produced a report
    FAILED = "failed"  # no usable outcome: see ``error``
    SKIPPED = "skipped"  # the PDF precheck refused it, so the model was never called


class TokenUsageRecord(BaseModel):
    input_tokens: int
    output_tokens: int
    total_tokens: int


class ErrorRecord(BaseModel):
    kind: str  # an ExtractionErrorKind value, or timeout/cancelled/busy/internal_error/...
    message: str  # safe to show: never document content


class ExtractionResult(BaseModel):
    """What a finished run stores. All fields are None while PROCESSING."""

    status: ExtractionStatus
    decision: Decision | None = None
    decision_reasons: list[str] = []
    model: str | None = None
    response_id: str | None = None
    usage: TokenUsageRecord | None = None
    extraction_latency_seconds: float | None = None  # the model call only
    guardrail_latency_ms: float | None = None
    duration_seconds: float | None = None  # the whole run, including the PDF read
    finished_at: datetime | None = None
    error: ErrorRecord | None = None
    precheck: list[GuardrailResult] | None = None  # only when SKIPPED
    guardrails: GuardrailReport | None = None
    claims: dict[str, Any] | None = None  # the model's raw, UNVERIFIED output


class ExtractionRecord(ExtractionResult):
    document_id: UUID
    attempt: int
    started_at: datetime
    lease_expires_at: datetime
    # PROCESSING past its lease: the run died (restart, crash) and may be started again.
    stale: bool = False


ClaimOutcome = Literal["claimed", "in_progress", "exists", "retry_limit", "no_document"]


def claim_decision(
    status: str,
    attempt: int,
    lease_expires_at: str | None,
    now: str,
    force: bool,
    max_attempts: int,
) -> Literal["claim", "in_progress", "exists", "retry_limit"]:
    """What a POST /extract does with the current state. Timestamps are fixed-width UTC ISO."""
    if status == "NEW":
        return "claim"
    if status == ExtractionStatus.PROCESSING and lease_expires_at and lease_expires_at >= now:
        return "in_progress"
    if status in (ExtractionStatus.COMPLETED, ExtractionStatus.SKIPPED):
        return "claim" if force else "exists"
    # FAILED, or PROCESSING whose lease ran out: a retry, bounded by max_attempts.
    return "retry_limit" if attempt >= max_attempts and not force else "claim"
