import json
from decimal import Decimal
from typing import Any

import pytest
from pydantic import TypeAdapter, ValidationError

from document_intelligence.documents import (
    DeliveryNote,
    Document,
    Evidence,
    Invoice,
    PurchaseOrder,
)

parse = TypeAdapter(Document)


def line(**overrides: Any) -> dict[str, Any]:
    base = {
        "sku": "SKU-1",
        "description": "Widget",
        "quantity": "10",
        "unit_price": "2.50",
        "currency": "EUR",
        "line_total": "25.00",
    }
    return {**base, **overrides}


def doc(document_type: str, **overrides: Any) -> dict[str, Any]:
    base: dict[str, Any] = {
        "document_id": "doc-1",
        "document_type": document_type,
        "document_number": "N-100",
        "date": "2026-03-01",
        "supplier": "Acme GmbH",
        "line_items": [line()],
    }
    if document_type != "purchase_order":
        base["purchase_order_reference"] = "PO-1"
    return {**base, **overrides}


@pytest.mark.parametrize(
    ("document_type", "model"),
    [("purchase_order", PurchaseOrder), ("delivery_note", DeliveryNote), ("invoice", Invoice)],
)
def test_valid_document_parses_to_matching_type(document_type: str, model: type) -> None:
    parsed = parse.validate_python(doc(document_type))

    assert isinstance(parsed, model)
    assert parsed.line_items[0].unit_price == Decimal("2.50")


def test_delivery_note_needs_only_sku_and_quantity() -> None:
    parsed = parse.validate_python(
        doc("delivery_note", line_items=[{"sku": "SKU-1", "quantity": "10"}])
    )

    # Absent values stay None; nothing is inferred.
    assert parsed.line_items[0].unit_price is None
    assert parsed.line_items[0].currency is None
    assert parsed.consistency_issues() == []  # nothing to compare, nothing reported


@pytest.mark.parametrize(
    ("document_type", "missing"),
    [
        ("purchase_order", "unit_price"),
        ("purchase_order", "currency"),
        ("invoice", "line_total"),
        ("invoice", "currency"),
        ("delivery_note", "quantity"),
    ],
)
def test_missing_required_line_field_is_rejected(document_type: str, missing: str) -> None:
    item = line()
    del item[missing]

    with pytest.raises(ValidationError, match=missing):
        parse.validate_python(doc(document_type, line_items=[item]))


@pytest.mark.parametrize(
    "overrides",
    [
        {"document_number": "  "},
        {"supplier": ""},
        {"date": "01/03/2026"},
        {"line_items": []},
        {"unexpected": "x"},
        {"document_type": "receipt"},
        {"line_items": [line(sku="")]},
        {"currency": "usd"},
        {"total_amount": "-1"},
        {"line_items": [line(currency="eur")]},
        {"line_items": [line(quantity="-1")]},
        {"line_items": [line(unit_price="NaN")]},
        {"line_items": [line(unit_price=2.5)]},  # floats are inexact money
    ],
)
def test_invalid_values_are_rejected(overrides: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        parse.validate_python({**doc("invoice"), **overrides})


def test_purchase_order_cannot_reference_a_purchase_order() -> None:
    with pytest.raises(ValidationError, match="cannot reference"):
        parse.validate_python(doc("purchase_order", purchase_order_reference="PO-0"))


def test_missing_purchase_order_reference_is_kept_as_none() -> None:
    payload = doc("invoice")
    del payload["purchase_order_reference"]

    assert parse.validate_python(payload).purchase_order_reference is None


def test_inconsistent_line_total_is_kept_and_reported() -> None:
    parsed = parse.validate_python(
        doc("invoice", line_items=[line(), line(sku="SKU-2", line_total="30.00")])
    )

    issues = parsed.consistency_issues()

    assert [i.field for i in issues] == ["line_items[1].line_total"]
    assert "30.00" in issues[0].message and "25.00" in issues[0].message


def test_consistent_document_has_no_issues() -> None:
    assert parse.validate_python(doc("invoice")).consistency_issues() == []


def test_evidence_is_validated() -> None:
    good = {"document_id": "doc-1", "page_number": 2, "source_text": "Qty 10"}
    parsed = parse.validate_python(doc("invoice", line_items=[line(evidence=[good])]))
    assert parsed.line_items[0].evidence == [Evidence(**good)]

    for bad in (
        {**good, "page_number": 0},
        {**good, "source_text": " "},
        {**good, "document_id": "other-doc"},  # must point at the owning document
    ):
        with pytest.raises(ValidationError):
            parse.validate_python(doc("invoice", evidence=[bad]))


def test_json_round_trip_keeps_decimal_precision() -> None:
    original = parse.validate_python(doc("invoice", line_items=[line(unit_price="0.10")]))

    dumped = original.model_dump_json()
    data = json.loads(dumped)

    assert data["document_type"] == "invoice"
    assert data["date"] == "2026-03-01"
    assert data["line_items"][0]["unit_price"] == "0.10"  # string, not a lossy float
    assert parse.validate_json(dumped) == original


def test_missing_sku_is_kept_as_none() -> None:
    item = line()
    del item["sku"]

    parsed = parse.validate_python(doc("invoice", line_items=[item]))

    assert parsed.line_items[0].sku is None


@pytest.mark.parametrize(
    ("extra", "expected_fields"),
    [
        ({"total_amount": "30.00", "tax_amount": "5.00", "discount_amount": "0"}, []),
        ({"total_amount": "20.00", "tax_amount": "0", "discount_amount": "5.00"}, []),
        ({"total_amount": "99.00", "tax_amount": "5.00", "discount_amount": "0"}, ["total_amount"]),
        # Tax and/or discount unknown: a different total is not provably wrong.
        ({"total_amount": "30.00"}, []),
        ({"total_amount": "30.00", "tax_amount": "5.00"}, []),
        ({"tax_amount": "5.00", "discount_amount": "0"}, []),
    ],
)
def test_document_total_is_checked_only_when_tax_and_discount_are_known(
    extra: dict[str, Any], expected_fields: list[str]
) -> None:
    parsed = parse.validate_python(doc("invoice", **extra))  # line total is 25.00

    assert [i.field for i in parsed.consistency_issues()] == expected_fields


def test_document_total_is_not_checked_across_mixed_currencies() -> None:
    parsed = parse.validate_python(
        doc(
            "invoice",
            line_items=[line(), line(currency="USD")],
            total_amount="1.00",
            tax_amount="0",
            discount_amount="0",
        )
    )

    assert parsed.consistency_issues() == []


@pytest.mark.parametrize(
    ("document_currency", "line_items", "expected_fields"),
    [
        ("EUR", [line()], ["total_amount"]),  # compatible: total 1.00 is checked and wrong
        ("USD", [line()], ["currency"]),  # conflict is reported, amounts not compared
        (None, [line(currency=None)], []),  # currency unknown everywhere: not comparable
        ("EUR", [line(currency=None)], ["total_amount"]),  # line inherits document currency
    ],
)
def test_document_total_requires_compatible_currencies(
    document_currency: str | None, line_items: list[dict[str, Any]], expected_fields: list[str]
) -> None:
    parsed = parse.validate_python(
        doc(
            "delivery_note",  # invoices and POs require a line currency
            currency=document_currency,
            line_items=line_items,
            total_amount="1.00",
            tax_amount="0",
            discount_amount="0",
        )
    )

    assert [i.field for i in parsed.consistency_issues()] == expected_fields
