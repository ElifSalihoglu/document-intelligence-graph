"""Domain model for purchase orders, delivery notes and invoices.

How problems are represented (nothing is ever guessed or defaulted):

* Missing: an optional field is ``None``. A field that the document type requires
  makes validation fail, so a half-extracted document cannot enter the domain.
* Invalid: wrong type, format or range raises ``pydantic.ValidationError``.
  Floats are rejected for money and quantities because they are already inexact.
* Inconsistent: values that are individually valid but contradict each other
  (``line_total`` != ``quantity`` * ``unit_price``) are real findings in a real
  document, so they are kept and reported by ``consistency_issues()``.
"""

from datetime import date
from decimal import Decimal
from enum import StrEnum
from typing import Annotated, Any, ClassVar, Literal

from pydantic import BaseModel, BeforeValidator, ConfigDict, Field, model_validator

_STRICT = ConfigDict(extra="forbid", str_strip_whitespace=True)


def _reject_float(value: Any) -> Any:
    if isinstance(value, float):
        raise ValueError("use a Decimal or a numeric string, not a float")
    return value


NonEmptyStr = Annotated[str, Field(min_length=1)]
Amount = Annotated[Decimal, BeforeValidator(_reject_float), Field(ge=0, allow_inf_nan=False)]
CurrencyCode = Annotated[str, Field(pattern=r"^[A-Z]{3}$")]


class DocumentType(StrEnum):
    PURCHASE_ORDER = "purchase_order"
    DELIVERY_NOTE = "delivery_note"
    INVOICE = "invoice"


class Evidence(BaseModel):
    """Where a value was read from in the source document."""

    model_config = _STRICT

    document_id: NonEmptyStr
    page_number: Annotated[int, Field(ge=1)]
    source_text: NonEmptyStr


class Issue(BaseModel):
    """A contradiction found between valid values."""

    model_config = _STRICT

    field: str
    message: str


class LineItem(BaseModel):
    """One document line; required fields besides the optional ``sku`` depend on type."""

    model_config = _STRICT

    sku: NonEmptyStr | None = None
    description: NonEmptyStr | None = None
    quantity: Amount | None = None
    unit_price: Amount | None = None
    currency: CurrencyCode | None = None
    line_total: Amount | None = None
    evidence: list[Evidence] = []

    def consistency_issues(self) -> list[Issue]:
        if self.quantity is None or self.unit_price is None or self.line_total is None:
            return []
        expected = self.quantity * self.unit_price
        if expected == self.line_total:
            return []
        return [
            Issue(
                field="line_total",
                message=f"line_total {self.line_total} != quantity * unit_price {expected}",
            )
        ]


class _Document(BaseModel):
    model_config = _STRICT

    # Line fields that every line of this document type must carry.
    required_line_fields: ClassVar[tuple[str, ...]] = ("quantity",)

    document_id: NonEmptyStr
    document_number: NonEmptyStr
    date: date
    supplier: NonEmptyStr
    currency: CurrencyCode | None = None
    total_amount: Amount | None = None
    # Optional components of total_amount. The total is only cross-checked when both are given.
    tax_amount: Amount | None = None
    discount_amount: Amount | None = None
    purchase_order_reference: NonEmptyStr | None = None
    line_items: Annotated[list[LineItem], Field(min_length=1)]
    evidence: list[Evidence] = []

    @model_validator(mode="after")
    def _check_lines_and_evidence(self) -> "_Document":
        for index, item in enumerate(self.line_items):
            missing = [f for f in self.required_line_fields if getattr(item, f) is None]
            if missing:
                raise ValueError(
                    f"line_items[{index}] is missing {', '.join(missing)} "
                    f"required for {self.document_type}"
                )
        all_evidence = [*self.evidence, *(e for item in self.line_items for e in item.evidence)]
        foreign = {e.document_id for e in all_evidence if e.document_id != self.document_id}
        if foreign:
            raise ValueError(f"evidence refers to other documents: {sorted(foreign)}")
        return self

    def consistency_issues(self) -> list[Issue]:
        issues = [
            Issue(field=f"line_items[{i}].{issue.field}", message=issue.message)
            for i, item in enumerate(self.line_items)
            for issue in item.consistency_issues()
        ]
        issues.extend(self._total_issues())
        return issues

    def _total_issues(self) -> list[Issue]:
        # Lines and document must agree on one known currency before amounts are compared.
        line_currencies = {item.currency for item in self.line_items if item.currency}
        if self.currency and line_currencies - {self.currency}:
            return [
                Issue(
                    field="currency",
                    message=f"document currency {self.currency} != line currencies "
                    f"{sorted(line_currencies)}",
                )
            ]
        currencies = line_currencies | ({self.currency} if self.currency else set())
        # Without explicit tax and discount the total cannot be proven wrong: either may be
        # included in it. Incomplete lines or an unknown/mixed currency cannot be summed.
        if self.total_amount is None or self.tax_amount is None or self.discount_amount is None:
            return []
        totals = [item.line_total for item in self.line_items]
        if None in totals or len(currencies) != 1:
            return []
        expected = sum(totals, Decimal(0)) + self.tax_amount - self.discount_amount
        if expected == self.total_amount:
            return []
        return [
            Issue(
                field="total_amount",
                message=(
                    f"total_amount {self.total_amount} != line totals + tax - discount {expected}"
                ),
            )
        ]


class PurchaseOrder(_Document):
    document_type: Literal[DocumentType.PURCHASE_ORDER] = DocumentType.PURCHASE_ORDER
    required_line_fields: ClassVar[tuple[str, ...]] = ("quantity", "unit_price", "currency")

    @model_validator(mode="after")
    def _no_self_reference(self) -> "PurchaseOrder":
        if self.purchase_order_reference is not None:
            raise ValueError("a purchase order cannot reference another purchase order")
        return self


class DeliveryNote(_Document):
    document_type: Literal[DocumentType.DELIVERY_NOTE] = DocumentType.DELIVERY_NOTE
    required_line_fields: ClassVar[tuple[str, ...]] = ("quantity",)


class Invoice(_Document):
    document_type: Literal[DocumentType.INVOICE] = DocumentType.INVOICE
    required_line_fields: ClassVar[tuple[str, ...]] = (
        "quantity",
        "unit_price",
        "currency",
        "line_total",
    )


Document = Annotated[PurchaseOrder | DeliveryNote | Invoice, Field(discriminator="document_type")]
