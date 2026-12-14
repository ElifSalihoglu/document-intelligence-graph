"""Deterministic policy: check results in, decision out. No I/O, no randomness.

* any failed CRITICAL extraction check       -> REJECTED
* otherwise any other failed extraction check -> REQUIRES_REVIEW
* otherwise ACCEPTED, but only if every required check, and every required field, passed at
  least once: a check that never ran (or was skipped) can never lead to ACCEPTED. The policy
  fails closed.

Financial findings are listed apart and never change the decision.
"""

from collections.abc import Sequence

from document_intelligence.guardrails.models import (
    CheckCategory,
    CheckStatus,
    Decision,
    GuardrailResult,
    PolicyDecision,
    Severity,
)

REQUIRED_CHECKS = frozenset(
    {
        "extraction.document_type",
        "limits.source",
        "limits.pdf_size",
        "pdf.readable",
        "pdf.text_layer",
        "conversion.domain_model",
        "evidence.value",
        "grounding.identifier",
        "grounding.date",
        "security.prompt_injection",
    }
)


PDF_CHECKS = frozenset({"limits.pdf_size", "pdf.readable", "pdf.text_layer"})


def decide(
    results: Sequence[GuardrailResult],
    required_checks: frozenset[str] = REQUIRED_CHECKS,
    required_fields: Sequence[str] = (),
) -> PolicyDecision:
    """``required_fields``: field paths that must each have a passed result."""
    failed = [r for r in results if r.status is CheckStatus.FAILED]
    findings = [r for r in failed if r.category is CheckCategory.FINANCIAL]
    failures = [r for r in failed if r.category is not CheckCategory.FINANCIAL]
    passed = {r.check_id for r in results if r.status is CheckStatus.PASSED}
    passed_fields = {r.field for r in results if r.status is CheckStatus.PASSED}
    missing = sorted(required_checks - passed) + [
        f"field:{f}" for f in required_fields if f not in passed_fields
    ]

    if any(r.severity is Severity.CRITICAL for r in failures):
        decision = Decision.REJECTED
    elif failures or missing:
        decision = Decision.REQUIRES_REVIEW
    else:
        decision = Decision.ACCEPTED

    reasons = {f"{r.check_id}:{r.code}" for r in failures}
    if not failures:
        reasons |= {f"missing_check:{m}" for m in missing}
    return PolicyDecision(
        decision=decision,
        reasons=sorted(reasons),
        extraction_failures=failures,
        financial_findings=findings,
    )
