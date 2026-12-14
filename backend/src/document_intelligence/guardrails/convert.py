"""Extraction claims -> domain models. Nothing is guessed, defaulted or repaired.

A blank text value counts as missing (``None``). Anything else that is not exactly a plain
number (``1234.50``), an ISO date or a valid domain value is a failure, never a best effort:
``"1,234.50"`` and ``"20260218"`` are rejected rather than reinterpreted.
"""

import re
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Any

from pydantic import TypeAdapter, ValidationError

from document_intelligence.documents import Document
from document_intelligence.extraction_schemas import (
    ClaimedEvidence,
    ClaimedValue,
    ExtractedDeliveryNote,
    ExtractedInvoice,
    ExtractedLine,
    ExtractedPurchaseOrder,
)

_AMOUNT = re.compile(r"\d{1,15}(\.\d{1,6})?")
_DATE = re.compile(r"\d{4}-\d{2}-\d{2}")  # date.fromisoformat alone also accepts "20260218"
_DOCUMENT = TypeAdapter(Document)
_MAX_FAILURES = 20

Extracted = ExtractedPurchaseOrder | ExtractedDeliveryNote | ExtractedInvoice


@dataclass(frozen=True)
class ConversionFailure:
    field: str
    code: str
    message: str  # field names only, never values


def convert(
    extracted: Extracted, document_id: str
) -> tuple[Document | None, list[ConversionFailure]]:
    failures: list[ConversionFailure] = []

    def fail(field: str, code: str, message: str) -> None:
        failures.append(ConversionFailure(field, code, message))

    def text(value: str | None) -> str | None:
        return (value or "").strip() or None

    def amount(claim: ClaimedValue, field: str) -> Decimal | None:
        raw = text(claim.value)
        if raw is None:
            return None
        if not _AMOUNT.fullmatch(raw):
            fail(field, "invalid_amount", "not a plain non-negative decimal number")
            return None
        return Decimal(raw)

    def evidence(*claims: ClaimedEvidence | None) -> list[dict[str, Any]]:
        return [
            {"document_id": document_id, "page_number": c.page_number, "source_text": c.source_text}
            for c in claims
            if c is not None
        ]

    def line(item: ExtractedLine) -> dict[str, Any]:
        return {
            "sku": text(item.sku),
            "description": text(item.description),
            "currency": text(item.currency),
            "quantity": amount(item.quantity, "quantity"),
            "unit_price": amount(item.unit_price, "unit_price"),
            "line_total": amount(item.line_total, "line_total"),
            "evidence": evidence(
                *item.evidence,
                item.quantity.evidence,
                item.unit_price.evidence,
                item.line_total.evidence,
            ),
        }

    raw_date = text(extracted.date)
    parsed_date: date | None = None
    if raw_date is not None:
        try:
            if not _DATE.fullmatch(raw_date):
                raise ValueError
            parsed_date = date.fromisoformat(raw_date)
        except ValueError:
            fail("date", "invalid_date", "not an ISO 8601 date (YYYY-MM-DD)")

    data = {
        "document_type": extracted.document_type,
        "document_id": document_id,  # the backend's id, never the model's
        "document_number": text(extracted.document_number),
        "date": parsed_date,
        "supplier": text(extracted.supplier),
        "currency": text(extracted.currency),
        "purchase_order_reference": text(extracted.purchase_order_reference),
        "total_amount": amount(extracted.total_amount, "total_amount"),
        "tax_amount": amount(extracted.tax_amount, "tax_amount"),
        "discount_amount": amount(extracted.discount_amount, "discount_amount"),
        "line_items": [line(item) for item in extracted.line_items],
        "evidence": evidence(
            *extracted.evidence,
            extracted.total_amount.evidence,
            extracted.tax_amount.evidence,
            extracted.discount_amount.evidence,
        ),
    }
    # Amount failures were reported above; validating the rest still reports what else is wrong.
    document = None
    try:
        document = _DOCUMENT.validate_python(data)
    except ValidationError as error:
        for e in error.errors():
            field = _path(e["loc"])
            if field == "date" and parsed_date is None and raw_date is not None:
                continue  # already reported as invalid_date
            message = (
                e["msg"].removeprefix("Value error, ")
                if e["type"] == "value_error"
                else ("missing, null or invalid value")
            )
            fail(field, e["type"], message)
    if failures:
        return None, failures[:_MAX_FAILURES]
    return document, []


def _path(loc: tuple[int | str, ...]) -> str:
    out = ""
    for part in loc:
        out += f"[{part}]" if isinstance(part, int) else (f".{part}" if out else str(part))
    return out or "document"
