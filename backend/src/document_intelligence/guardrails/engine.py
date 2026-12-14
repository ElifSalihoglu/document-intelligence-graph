"""Deterministic guardrails: checks every extraction before it may become graph data.

``GuardrailEngine.evaluate`` is synchronous and CPU-bound (PDF parsing): call it with
``asyncio.to_thread`` from async code. It makes no network or LLM call, and its output depends
only on its inputs. Every check execution is recorded as a ``GuardrailResult``.
"""

import time
from collections.abc import Iterator
from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from document_intelligence.documents import Document
from document_intelligence.extraction_schemas import (
    ClaimedEvidence,
    ExtractedDeliveryNote,
    ExtractedInvoice,
    ExtractedPurchaseOrder,
    UnknownDocument,
)
from document_intelligence.guardrails import evidence as ev
from document_intelligence.guardrails.convert import convert
from document_intelligence.guardrails.injection import scan
from document_intelligence.guardrails.models import (
    CheckCategory,
    CheckStatus,
    Decision,
    GuardrailReport,
    GuardrailResult,
    PolicyDecision,
    Severity,
)
from document_intelligence.guardrails.pdf_text import (
    PdfLimitExceeded,
    PdfText,
    PdfUnreadable,
    load_pdf_text,
    normalize,
)
from document_intelligence.guardrails.policy import PDF_CHECKS, decide

C = CheckCategory
Extraction = ExtractedPurchaseOrder | ExtractedDeliveryNote | ExtractedInvoice | UnknownDocument
_MAX_SECURITY_RESULTS = 20


@dataclass(frozen=True)
class GuardrailLimits:
    max_pages: int = 20
    max_text_chars: int = 200_000  # extracted text over the whole PDF
    max_line_items: int = 200
    max_evidence_items: int = 1_000
    max_quote_chars: int = 300  # a quote must not be able to cover a whole page
    max_field_chars: int = 500
    max_pdf_bytes: int = 20 * 1024 * 1024  # same as the upload limit
    parse_timeout_seconds: float = 10.0  # wall-clock bound on parsing one PDF
    # Parse in a child process that is killed on timeout. Turn off only where processes cannot
    # be spawned; then the timeout is only checked between pages.
    isolate_parsing: bool = True


@dataclass(frozen=True)
class PdfPrecheck:
    """PDF checks that need no extraction, so they can run before the model is called."""

    policy: PolicyDecision
    results: list[GuardrailResult]
    text: PdfText | None  # reused by ``evaluate`` so the PDF is parsed once

    @property
    def can_extract(self) -> bool:
        return self.policy.decision is Decision.ACCEPTED


class _Recorder:
    def __init__(self) -> None:
        self.results: list[GuardrailResult] = []
        self.required_fields: list[str] = []

    @staticmethod
    def start() -> float:
        return time.perf_counter()

    def _add(self, started: float, **fields: Any) -> None:
        latency = (time.perf_counter() - started) * 1000
        self.results.append(GuardrailResult(latency_ms=latency, **fields))

    def ok(self, check_id: str, category: C, field: str | None, message: str, t: float) -> None:
        self._add(
            t, check_id=check_id, category=category, status=CheckStatus.PASSED,
            severity=Severity.INFO, field=field, message=message,
        )  # fmt: skip

    def skip(self, check_id: str, category: C, message: str, t: float) -> None:
        self._add(
            t, check_id=check_id, category=category, status=CheckStatus.SKIPPED,
            severity=Severity.INFO, message=message,
        )  # fmt: skip

    def fail(
        self, check_id: str, category: C, severity: Severity, field: str | None, code: str,
        message: str, t: float,
    ) -> None:  # fmt: skip
        self._add(
            t, check_id=check_id, category=category, status=CheckStatus.FAILED,
            severity=severity, field=field, code=code, message=message,
        )  # fmt: skip

    def verdict(
        self, check_id: str, category: C, field: str, v: ev.Verdict, ok_message: str, t: float
    ) -> None:
        if v.code is None:
            self.ok(check_id, category, field, ok_message, t)
        else:
            self.fail(check_id, category, v.severity, field, v.code, _VERDICT_MESSAGES[v.code], t)


_VERDICT_MESSAGES = {
    "page_out_of_range": "The cited page does not exist in the PDF.",
    "page_without_text": "The cited page has no text layer, so the quote cannot be verified.",
    "quote_not_found": "The quote is not in the PDF text.",
    "quote_on_other_page": "The quote is on a different page than the one cited.",
    "value_not_in_quote": "The value is not a number in its own quote.",
    "wrong_row": "The quote's row belongs to another field or line item.",
    "row_unverifiable": "The value cannot be tied to its label or line item in the quote.",
    "wrong_column": "The number printed in this column of the row is a different value.",
    "column_unverifiable": "The column of the value cannot be determined (no usable header).",
    "duplicate_row_mismatch": "Several lines share this SKU and the quote is not this line's row.",
    "missing_evidence": "The value has no evidence.",
    "not_in_source": "Not found in the PDF text.",
    "date_ambiguous": "The date is printed in a day/month format that can be read two ways.",
    "date_unlabelled": "The date is printed, but not on a line labelled as a date.",
}


class GuardrailEngine:
    def __init__(self, limits: GuardrailLimits | None = None) -> None:
        self._limits = limits or GuardrailLimits()

    def precheck_pdf(self, pdf: bytes) -> PdfPrecheck:
        """Apply the PDF limits and text-layer check; call before paying for an extraction."""
        rec = _Recorder()
        text = self._inspect_pdf(rec, pdf)
        return PdfPrecheck(decide(rec.results, PDF_CHECKS), rec.results, text)

    def evaluate(
        self,
        extracted: Extraction,
        pdf: bytes,
        document_id: str,
        precheck: PdfPrecheck | None = None,
    ) -> GuardrailReport:
        started = time.perf_counter()
        rec = _Recorder()
        document = self._run(rec, extracted, pdf, document_id, precheck)
        policy = decide(rec.results, required_fields=rec.required_fields)
        return GuardrailReport(
            document_id=document_id,
            policy=policy,
            results=rec.results,
            verified_document=document if policy.decision is Decision.ACCEPTED else None,
            review_candidate=document if policy.decision is Decision.REQUIRES_REVIEW else None,
            total_latency_ms=(time.perf_counter() - started) * 1000,
        )

    def _inspect_pdf(self, rec: _Recorder, pdf: bytes) -> PdfText | None:
        lim = self._limits
        t = rec.start()
        if len(pdf) > lim.max_pdf_bytes:
            rec.fail("limits.pdf_size", C.LIMITS, Severity.CRITICAL, None, "over_limit",
                     "The PDF is larger than the configured limit.", t)  # fmt: skip
            return None
        rec.ok("limits.pdf_size", C.LIMITS, None, "The PDF size is within the limit.", t)

        t = rec.start()
        try:
            text = load_pdf_text(
                pdf, lim.max_pages, lim.max_text_chars, lim.parse_timeout_seconds,
                lim.isolate_parsing,
            )  # fmt: skip
        except PdfLimitExceeded as error:
            rec.fail(f"limits.{error.code}", C.LIMITS, Severity.CRITICAL, None, "over_limit",
                     "The PDF exceeds a configured page, text or time limit.", t)  # fmt: skip
            return None
        except PdfUnreadable as error:
            rec.fail("pdf.readable", C.PDF, Severity.WARNING, None, error.code,
                     "The PDF cannot be read, so nothing can be verified.", t)  # fmt: skip
            return None
        rec.ok("pdf.readable", C.PDF, None, "The PDF was parsed.", t)

        t = rec.start()
        if text.has_text_layer:
            rec.ok("pdf.text_layer", C.PDF, None, "The PDF has a text layer.", t)
        else:
            rec.fail("pdf.text_layer", C.PDF, Severity.WARNING, None, "no_text_layer",
                     "No usable text layer (scanned or image-only PDF); evidence cannot be "
                     "verified.", t)  # fmt: skip
        return text

    def _run(
        self,
        rec: _Recorder,
        extracted: Extraction,
        pdf: bytes,
        document_id: str,
        precheck: PdfPrecheck | None,
    ) -> Document | None:
        t = rec.start()
        if isinstance(extracted, UnknownDocument):
            rec.fail(
                "extraction.document_type", C.EXTRACTION, Severity.CRITICAL, "document_type",
                "unknown_document", "The document is not a supported type.", t,
            )  # fmt: skip
            return None
        rec.ok("extraction.document_type", C.EXTRACTION, "document_type", "Supported type.", t)

        t = rec.start()
        if (problem := self._source_limit_problem(extracted)) is not None:
            code, field = problem
            rec.fail("limits.source", C.LIMITS, Severity.CRITICAL, field, code,
                     "The extraction exceeds a configured size limit.", t)  # fmt: skip
            return None
        rec.ok("limits.source", C.LIMITS, None, "Extraction size is within limits.", t)

        if precheck is not None:
            rec.results.extend(precheck.results)
            text = precheck.text
        else:
            text = self._inspect_pdf(rec, pdf)
        if text is None:
            return None
        has_text = text.has_text_layer

        t = rec.start()
        document, failures = convert(extracted, document_id)
        if document is not None:
            rec.ok("conversion.domain_model", C.EXTRACTION, None, "Valid domain document.", t)
            rec.required_fields = ["document_number", "date", "supplier"] + [
                f"line_items[{n}].{f}"
                for n in range(len(document.line_items))
                for f in type(document).required_line_fields
            ]
        for failure in failures:
            rec.fail("conversion.domain_model", C.EXTRACTION, Severity.WARNING, failure.field,
                     failure.code, failure.message, t)  # fmt: skip

        if document is not None and has_text:
            self._check_evidence(rec, extracted, document, text)
            self._check_grounding(rec, document, text)
        else:
            reason = "no text layer" if document is not None else "the extraction is invalid"
            for check_id in ("evidence.value", "grounding.identifier", "grounding.date"):
                rec.skip(check_id, C.EVIDENCE, f"Not run: {reason}.", rec.start())
        self._check_injection(rec, extracted, text)
        if document is not None:
            self._check_financial(rec, document)
        return document

    # -- limits ---------------------------------------------------------------------------

    def _source_limit_problem(self, extracted: Any) -> tuple[str, str | None] | None:
        lim = self._limits
        if len(extracted.line_items) > lim.max_line_items:
            return "too_many_line_items", "line_items"
        quotes = 0
        for path, value in _strings(extracted.model_dump()):
            if path.endswith("source_text"):
                quotes += 1
                if len(value) > lim.max_quote_chars:
                    return "quote_too_long", path
            elif len(value) > lim.max_field_chars:
                return "field_too_long", path
        if quotes > lim.max_evidence_items:
            return "too_many_evidence_items", "evidence"
        return None

    # -- evidence -------------------------------------------------------------------------

    def _check_evidence(
        self, rec: _Recorder, extracted: Any, document: Document, text: PdfText
    ) -> None:
        def quotes(owner: str, items: list[ClaimedEvidence]) -> None:
            for i, item in enumerate(items):
                t = rec.start()
                v, _ = ev.verify_quote(text, item.page_number, item.source_text)
                rec.verdict("evidence.quote", C.EVIDENCE, f"{owner}evidence[{i}]", v,
                            "The quote is on the cited page.", t)  # fmt: skip

        def value(claim: Any, amount: Decimal, own, foreign, **extra: Any) -> ev.Verdict:
            if claim.evidence is None:
                return ev.Verdict("missing_evidence", Severity.WARNING)
            return ev.verify_value(text, claim.evidence.page_number, claim.evidence.source_text,
                                   amount, own, foreign, **extra)  # fmt: skip

        quotes("", extracted.evidence)
        for name, (own, foreign) in ev.DOCUMENT_LABELS.items():
            amount = getattr(document, name)
            if amount is None:
                continue  # missing stays missing; nothing was claimed
            t = rec.start()
            v = value(getattr(extracted, name), amount, own, foreign)
            rec.verdict("evidence.value", C.EVIDENCE, name, v, "The value is on its row.", t)

        anchors = [
            normalize(item.sku or item.description or "") or None for item in extracted.line_items
        ]
        printed = {a: ev.rows_with(text, ev.term(a)) for a in set(anchors) if a}
        for n, (item, line) in enumerate(
            zip(extracted.line_items, document.line_items, strict=True)
        ):
            prefix = f"line_items[{n}]."
            quotes(prefix, item.evidence)
            anchor = anchors[n]
            expected_row = self._check_line_identity(rec, prefix, line, anchors, n, printed, text)
            own = ev.term(anchor) if anchor else None
            foreign = ev.any_of(*[ev.term(a) for a in set(anchors) if a and a != anchor])
            blank = (line.sku or "", line.description or "")
            for name in ev.LINE_FIELDS:
                amount = getattr(line, name)
                if amount is not None:
                    t = rec.start()
                    v = value(getattr(item, name), amount, own, foreign, blank=blank,
                              column=name, expected_row=expected_row)  # fmt: skip
                    rec.verdict("evidence.value", C.EVIDENCE, prefix + name, v,
                                "The value is in its line item's row and column.", t)  # fmt: skip

    @staticmethod
    def _check_line_identity(
        rec: _Recorder, prefix: str, line: Any, anchors: list[str | None], n: int,
        printed: dict[str, list[tuple[int, int]]], text: PdfText,
    ) -> tuple[int, int] | None:  # fmt: skip
        """Each extracted line must be one printed row; lines sharing an anchor get their own row.

        Returns the row this line must be quoted from when its SKU/description is shared.
        """
        anchor = anchors[n]
        if anchor is None:
            return None
        t = rec.start()
        field = prefix.rstrip(".")
        same = [k for k, a in enumerate(anchors) if a == anchor]
        rows = printed[anchor]
        code = None
        if len(rows) != len(same):
            code = "line_count_mismatch"
        elif (
            line.sku
            and line.description
            and not ev.rows_with(
                text, lambda s: ev.term(line.sku)(s) and ev.term(line.description)(s)
            )
        ):
            code = "sku_description_split"
        if code:
            rec.fail("evidence.line_identity", C.EVIDENCE, Severity.WARNING, field, code,
                     "The line items do not map one-to-one onto printed rows.", t)  # fmt: skip
            return None
        rec.ok("evidence.line_identity", C.EVIDENCE, field, "One printed row per line item.", t)
        return rows[same.index(n)] if len(same) > 1 else None

    def _check_grounding(self, rec: _Recorder, document: Document, text: PdfText) -> None:
        identifiers = [
            ("document_number", document.document_number),
            ("supplier", document.supplier),
            ("purchase_order_reference", document.purchase_order_reference),
        ]
        identifiers += [
            (f"line_items[{n}].sku", line.sku) for n, line in enumerate(document.line_items)
        ]
        for field, identifier in identifiers:
            if identifier is None:
                continue
            t = rec.start()
            if ev.is_in_source(text, identifier):
                rec.ok("grounding.identifier", C.EVIDENCE, field, "Found in the PDF text.", t)
            else:
                rec.fail("grounding.identifier", C.EVIDENCE, Severity.CRITICAL, field,
                         "not_in_source", "Not found in the PDF text.", t)  # fmt: skip

        # Printed text the model may have normalized or invented: unverifiable means review.
        t = rec.start()
        rec.verdict("grounding.date", C.EVIDENCE, "date", ev.date_verdict(text, document.date),
                    "The date is printed on a labelled line.", t)  # fmt: skip
        values = [("currency", document.currency)] + [
            (f"line_items[{n}].currency", line.currency)
            for n, line in enumerate(document.line_items)
        ]
        for field, code in values:
            if code is not None:
                t = rec.start()
                found = ev.currency_in_source(text, code)
                v = ev.VERIFIED if found else ev.Verdict("not_in_source", Severity.WARNING)
                rec.verdict("grounding.currency", C.EVIDENCE, field, v,
                            "The currency is printed.", t)  # fmt: skip
        for n, line in enumerate(document.line_items):
            if line.description is not None:
                t = rec.start()
                found = ev.is_in_source(text, line.description)
                v = ev.VERIFIED if found else ev.Verdict("not_in_source", Severity.WARNING)
                rec.verdict("grounding.description", C.EVIDENCE, f"line_items[{n}].description", v,
                            "The description is printed.", t)  # fmt: skip

    # -- security -------------------------------------------------------------------------

    def _check_injection(self, rec: _Recorder, extracted: Any, text: PdfText) -> None:
        t = rec.start()
        sources = [(f"pdf.page[{i + 1}]", page.raw) for i, page in enumerate(text.pages)]
        sources += _strings(extracted.model_dump())
        hits = [(field, signal) for field, raw in sources for signal in scan(raw)]
        for field, signal in hits[:_MAX_SECURITY_RESULTS]:
            rec.fail("security.prompt_injection", C.SECURITY, Severity.WARNING, field, signal,
                     "Prompt-injection signal (a heuristic, not proof).", t)  # fmt: skip
        if not hits:
            rec.ok("security.prompt_injection", C.SECURITY, None,
                   "No known signal. This is not a guarantee.", t)  # fmt: skip

    # -- financial ------------------------------------------------------------------------

    def _check_financial(self, rec: _Recorder, document: Document) -> None:
        t = rec.start()
        issues = document.consistency_issues()
        for issue in issues:
            rec.fail("financial.consistency", C.FINANCIAL, Severity.WARNING, issue.field,
                     "inconsistent_values", issue.message, t)  # fmt: skip
        if not issues:
            rec.ok("financial.consistency", C.FINANCIAL, None, "Amounts are consistent.", t)


def _strings(node: Any, path: str = "") -> Iterator[tuple[str, str]]:
    if isinstance(node, str):
        yield path, node
    elif isinstance(node, dict):
        for key, child in node.items():
            yield from _strings(child, f"{path}.{key}" if path else key)
    elif isinstance(node, list):
        for i, child in enumerate(node):
            yield from _strings(child, f"{path}[{i}]")
