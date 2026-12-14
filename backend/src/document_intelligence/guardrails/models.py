"""Data contract of the guardrails engine.

``GuardrailReport`` is the only thing downstream code (graph loading) may consume, and only
``verified_document`` is graph data. It is set exactly when the decision is ACCEPTED; the model
validator makes any other combination unrepresentable. ``review_candidate`` exists for a human
reviewer and is never graph data. Messages never contain document content.
"""

from enum import StrEnum
from typing import Annotated, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

from document_intelligence.documents import Document

_FROZEN = ConfigDict(frozen=True, extra="forbid")


class CheckStatus(StrEnum):
    PASSED = "passed"
    FAILED = "failed"
    SKIPPED = "skipped"  # not run because an earlier check made it impossible or pointless


class Severity(StrEnum):
    """How bad a FAILED check is. Passed and skipped checks are INFO."""

    INFO = "info"
    WARNING = "warning"  # cannot be trusted automatically: a human must look
    CRITICAL = "critical"  # contradicted, fabricated or over a limit: reject


class CheckCategory(StrEnum):
    EXTRACTION = "extraction"  # document type, conversion into the domain model
    LIMITS = "limits"
    PDF = "pdf"
    EVIDENCE = "evidence"
    SECURITY = "security"
    FINANCIAL = "financial"  # the document itself is inconsistent; not an extraction error


class Decision(StrEnum):
    ACCEPTED = "accepted"
    REQUIRES_REVIEW = "requires_review"
    REJECTED = "rejected"


class GuardrailResult(BaseModel):
    model_config = _FROZEN

    check_id: str
    category: CheckCategory
    status: CheckStatus
    severity: Severity
    field: str | None = None  # path in the document, e.g. ``line_items[1].quantity``
    code: str | None = None  # machine-readable failure reason; set exactly when FAILED
    message: str
    latency_ms: Annotated[float, Field(ge=0)]

    @model_validator(mode="after")
    def _code_iff_failed(self) -> Self:
        if (self.status is CheckStatus.FAILED) != (self.code is not None):
            raise ValueError("code is required for, and only for, a failed check")
        if self.status is not CheckStatus.FAILED and self.severity is not Severity.INFO:
            raise ValueError("only a failed check has a severity above info")
        return self


class PolicyDecision(BaseModel):
    model_config = _FROZEN

    decision: Decision
    reasons: list[str]  # ``check_id:code`` of what decided it, sorted
    # Failures that make the extraction untrustworthy (limits, PDF, conversion, evidence,
    # security). They alone decide ACCEPTED / REQUIRES_REVIEW / REJECTED.
    extraction_failures: list[GuardrailResult]
    # Inconsistencies in the document's own numbers. They never change the decision: a
    # faithfully extracted, inconsistent invoice is a finding, not an extraction error.
    financial_findings: list[GuardrailResult]


class GuardrailReport(BaseModel):
    model_config = _FROZEN

    document_id: str
    policy: PolicyDecision
    results: list[GuardrailResult]
    verified_document: Document | None = None  # graph data: only when ACCEPTED
    review_candidate: Document | None = None  # for a human only: only when REQUIRES_REVIEW
    total_latency_ms: Annotated[float, Field(ge=0)]

    @model_validator(mode="after")
    def _documents_follow_decision(self) -> Self:
        decision = self.policy.decision
        if decision is Decision.ACCEPTED and self.verified_document is None:
            raise ValueError("an accepted report carries the verified document")
        if decision is not Decision.ACCEPTED and self.verified_document is not None:
            raise ValueError("only an accepted report may carry a verified document")
        if decision is not Decision.REQUIRES_REVIEW and self.review_candidate is not None:
            raise ValueError("only a report that requires review may carry a candidate")
        return self
