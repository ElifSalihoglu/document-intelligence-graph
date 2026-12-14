"""Schemas for what the model returns when it reads a document.

Deliberately separate from the domain models in ``documents.py``: these describe the raw,
unverified claims of an AI model and are shaped for OpenAI Structured Outputs (every field
present, unknown values ``None``, amounts and dates as text exactly as extracted). Turning
them into domain objects, and checking them, is a later step.
"""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class _Schema(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ClaimedEvidence(_Schema):
    """Where the model says a value was read. Unverified: the model may be wrong or lying."""

    page_number: int = Field(description="1-based page number of the quote.")
    source_text: str = Field(description="Short verbatim quote from that page.")


class ClaimedValue(_Schema):
    """A critical value with the quote it was read from; both null when the document is silent.

    A value without evidence is possible and means the claim is unsupported.
    """

    value: str | None
    evidence: ClaimedEvidence | None


class ExtractedLine(_Schema):
    sku: str | None
    description: str | None
    quantity: ClaimedValue
    unit_price: ClaimedValue
    currency: str | None
    line_total: ClaimedValue
    evidence: list[ClaimedEvidence] = Field(
        description="Quotes for this line's other fields (sku, description, currency)."
    )


class _ExtractedFields(_Schema):
    document_number: str | None
    date: str | None = Field(
        description="ISO 8601 (YYYY-MM-DD), or null if not stated or ambiguous."
    )
    supplier: str | None
    purchase_order_reference: str | None
    currency: str | None
    total_amount: ClaimedValue
    tax_amount: ClaimedValue
    discount_amount: ClaimedValue
    line_items: list[ExtractedLine]
    evidence: list[ClaimedEvidence] = Field(
        description="Quotes for the other document-level fields (number, date, supplier, ...)."
    )


class ExtractedPurchaseOrder(_ExtractedFields):
    document_type: Literal["purchase_order"]


class ExtractedDeliveryNote(_ExtractedFields):
    document_type: Literal["delivery_note"]


class ExtractedInvoice(_ExtractedFields):
    document_type: Literal["invoice"]


class UnknownDocument(_Schema):
    """The document is none of the three supported types, or it is unclear which."""

    document_type: Literal["unknown"]
    reason: str = Field(description="One short sentence on why it was not classified.")


class ExtractionResponse(_Schema):
    document: ExtractedPurchaseOrder | ExtractedDeliveryNote | ExtractedInvoice | UnknownDocument
