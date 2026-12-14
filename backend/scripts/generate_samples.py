"""Generate the synthetic sample set under data/samples/.

Run from backend/:  uv run python scripts/generate_samples.py [output_dir]

Eight scenarios, each with a purchase order, a delivery note and an invoice (24 PDFs), plus a
``ground_truth.json`` per scenario holding the three documents (validated by the domain models)
and the findings a correct analysis must report. Everything is derived from ``SEED`` so
the output is reproducible. All companies, products and numbers are invented.
"""

import random
import sys
from datetime import date, timedelta
from decimal import Decimal
from enum import StrEnum
from pathlib import Path
from xml.sax.saxutils import escape

from pydantic import BaseModel, ConfigDict
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from document_intelligence.documents import (
    DeliveryNote,
    Document,
    DocumentType,
    Invoice,
    LineItem,
    PurchaseOrder,
)

SEED = 20260101
DEFAULT_OUTPUT = Path(__file__).resolve().parents[2] / "data" / "samples"
BUYER = "Harbor Pine Manufacturing Ltd"
TAX_RATE = Decimal("0.20")
CENT = Decimal("0.01")
# The finding is always planted on this line (0-based) of a three-line document.
FAULT_LINE = 1

SUPPLIERS = [
    "Veldmark Industrial Supply GmbH",
    "Brightwater Components Ltd",
    "Corvane Fasteners S.A.",
    "Ostrel Tooling B.V.",
    "Maplewick Hardware Inc",
    "Tarnholt Metals AS",
    "Quillon Packaging Co",
    "Zephyrine Electrical Ltd",
]
CURRENCIES = ["EUR", "GBP", "EUR", "USD", "EUR", "GBP", "USD", "EUR"]
PRODUCTS = [
    ("HX-1001", "Hex bolt M8 x 40, zinc plated", "0.18"),
    ("HX-1002", "Hex nut M8, zinc plated", "0.06"),
    ("WS-2010", "Flat washer 8 mm, stainless", "0.04"),
    ("BR-3300", "Ball bearing 6204-2RS", "4.35"),
    ("GK-4120", "Rubber gasket 50 mm", "1.20"),
    ("CB-5005", "Copper busbar 200 mm", "12.90"),
    ("PK-6001", "Cardboard carton 400x300x200", "0.95"),
    ("FL-7100", "LED floodlight 30 W", "18.40"),
    ("CT-8200", "Cable tie 300 mm, pack of 100", "3.10"),
    ("SV-9050", "Solenoid valve 24 V, 1/2 inch", "27.60"),
    ("HS-1150", "Hydraulic hose 1 m, 10 mm", "9.75"),
    ("PL-2250", "Pallet label roll, 500 pcs", "6.40"),
]

SCENARIOS = {
    "normal_match": "Order, delivery and invoice agree.",
    "over_invoicing": "Invoice bills more units than were delivered.",
    "under_delivery": "Fewer units delivered than ordered; the invoice bills what arrived.",
    "over_delivery": "More units delivered than ordered; the invoice bills the ordered quantity.",
    "price_mismatch": "Invoice unit price differs from the purchase order price.",
    "line_total_error": "An invoice line total is not quantity times unit price.",
    "missing_po_reference": "The invoice carries no purchase order reference.",
    "missing_sku": "An invoice line has no SKU, only a description.",
}


class FindingCode(StrEnum):
    QUANTITY_OVER_INVOICED = "quantity_over_invoiced"
    UNDER_DELIVERY = "under_delivery"
    OVER_DELIVERY = "over_delivery"
    UNIT_PRICE_MISMATCH = "unit_price_mismatch"
    LINE_TOTAL_MISMATCH = "line_total_mismatch"
    MISSING_PO_REFERENCE = "missing_po_reference"
    MISSING_SKU = "missing_sku"


class ExpectedFinding(BaseModel):
    model_config = ConfigDict(extra="forbid")

    code: FindingCode
    document_type: DocumentType
    line_index: int | None = None  # 0-based index into line_items
    detail: str


class GroundTruth(BaseModel):
    model_config = ConfigDict(extra="forbid")

    scenario: str
    description: str
    seed: int
    documents: list[Document]
    expected_findings: list[ExpectedFinding]


def _money(value: Decimal) -> Decimal:
    return value.quantize(CENT)


def build_scenario(index: int, name: str) -> GroundTruth:
    rng = random.Random(f"{SEED}/{name}")
    supplier, currency = SUPPLIERS[index], CURRENCIES[index]
    products = rng.sample(PRODUCTS, 3)
    factors = [Decimal(rng.choice(["0.95", "1.00", "1.05"])) for _ in products]
    prices = [_money(Decimal(p[2]) * f) for p, f in zip(products, factors, strict=True)]
    ordered = [rng.choice([20, 25, 40, 50, 100, 120]) for _ in products]
    delivered, invoiced, invoice_prices = list(ordered), list(ordered), list(prices)
    total_error = Decimal(0)
    invoice_sku = [p[0] for p in products]
    reference = f"PO-2026-{1000 + index * 17}"
    po_reference: str | None = reference
    findings: list[ExpectedFinding] = []

    def find(code: FindingCode, document_type: DocumentType, detail: str, line: int | None = None):
        findings.append(
            ExpectedFinding(code=code, document_type=document_type, line_index=line, detail=detail)
        )

    i = FAULT_LINE
    sku = products[i][0]
    match name:
        case "normal_match":
            pass
        case "over_invoicing":
            invoiced[i] = ordered[i] + rng.choice([5, 10, 20])
            find(
                FindingCode.QUANTITY_OVER_INVOICED,
                DocumentType.INVOICE,
                f"{sku}: invoiced {invoiced[i]} but delivered {delivered[i]}",
                i,
            )
        case "under_delivery":
            delivered[i] = ordered[i] - rng.choice([5, 10])
            invoiced = list(delivered)
            find(
                FindingCode.UNDER_DELIVERY,
                DocumentType.DELIVERY_NOTE,
                f"{sku}: delivered {delivered[i]} but ordered {ordered[i]}",
                i,
            )
        case "over_delivery":
            delivered[i] = ordered[i] + rng.choice([5, 10, 20])
            find(
                FindingCode.OVER_DELIVERY,
                DocumentType.DELIVERY_NOTE,
                f"{sku}: delivered {delivered[i]} but ordered {ordered[i]}",
                i,
            )
        case "price_mismatch":
            invoice_prices[i] = _money(prices[i] * Decimal("1.10"))
            find(
                FindingCode.UNIT_PRICE_MISMATCH,
                DocumentType.INVOICE,
                f"{sku}: invoiced at {invoice_prices[i]} but ordered at {prices[i]}",
                i,
            )
        case "line_total_error":
            total_error = Decimal(rng.choice([5, 10, 25]))
            expected = _money(invoiced[i] * invoice_prices[i])
            find(
                FindingCode.LINE_TOTAL_MISMATCH,
                DocumentType.INVOICE,
                f"{sku}: line total {expected + total_error} but "
                f"{invoiced[i]} x {invoice_prices[i]} = {expected}",
                i,
            )
        case "missing_po_reference":
            find(
                FindingCode.MISSING_PO_REFERENCE,
                DocumentType.INVOICE,
                "invoice has no purchase order reference",
            )
        case "missing_sku":
            find(
                FindingCode.MISSING_SKU,
                DocumentType.INVOICE,
                f"line '{products[i][1]}' has no SKU",
                i,
            )
        case _:
            raise ValueError(f"unknown scenario {name}")

    def lines(quantities, unit_prices, skus, *, priced: bool, error: Decimal = Decimal(0)):
        return [
            LineItem(
                sku=skus[n],
                description=products[n][1],
                quantity=Decimal(quantities[n]),
                **(
                    {
                        "unit_price": unit_prices[n],
                        "currency": currency,
                        "line_total": _money(quantities[n] * unit_prices[n])
                        + (error if n == i else 0),
                    }
                    if priced
                    else {}
                ),
            )
            for n in range(len(products))
        ]

    start = date(2026, 1, 5) + timedelta(days=rng.randrange(0, 60))
    delivery_date = start + timedelta(days=rng.randrange(3, 11))
    invoice_date = delivery_date + timedelta(days=rng.randrange(1, 6))
    skus = [p[0] for p in products]
    if name == "missing_sku":
        invoice_sku[i] = None
    if name == "missing_po_reference":
        po_reference = None

    order_lines = lines(ordered, prices, skus, priced=True)
    invoice_lines = lines(invoiced, invoice_prices, invoice_sku, priced=True, error=total_error)
    subtotal = sum((line.line_total for line in invoice_lines), Decimal(0))
    tax = _money(subtotal * TAX_RATE)
    number = 100 + index
    documents: list[Document] = [
        PurchaseOrder(
            document_id=f"{name}-po",
            document_number=reference,
            date=start,
            supplier=supplier,
            currency=currency,
            total_amount=sum((line.line_total for line in order_lines), Decimal(0)),
            line_items=order_lines,
        ),
        DeliveryNote(
            document_id=f"{name}-dn",
            document_number=f"DN-2026-{number}",
            date=delivery_date,
            supplier=supplier,
            purchase_order_reference=reference,
            line_items=lines(delivered, prices, skus, priced=False),
        ),
        Invoice(
            document_id=f"{name}-inv",
            document_number=f"INV-2026-{number}",
            date=invoice_date,
            supplier=supplier,
            currency=currency,
            purchase_order_reference=po_reference,
            total_amount=subtotal + tax,
            tax_amount=tax,
            discount_amount=Decimal(0),
            line_items=invoice_lines,
        ),
    ]
    return GroundTruth(
        scenario=name,
        description=SCENARIOS[name],
        seed=SEED,
        documents=documents,
        expected_findings=findings,
    )


TITLES = {
    DocumentType.PURCHASE_ORDER: ("PURCHASE ORDER", "Purchase Order No"),
    DocumentType.DELIVERY_NOTE: ("DELIVERY NOTE", "Delivery Note No"),
    DocumentType.INVOICE: ("INVOICE", "Invoice No"),
}


def render_pdf(document: Document, path: Path) -> None:
    title, number_label = TITLES[document.document_type]
    styles = getSampleStyleSheet()
    body, heading = styles["Normal"], styles["Title"]

    def text(value: str) -> Paragraph:
        return Paragraph(escape(value), body)

    story = [Paragraph(title, heading), Spacer(1, 4 * mm)]
    header = [
        f"{number_label}: {document.document_number}",
        f"Date: {document.date.isoformat()}",
        f"Supplier: {document.supplier}",
        f"Buyer: {BUYER}",
    ]
    if document.purchase_order_reference is not None:
        header.append(f"PO Reference: {document.purchase_order_reference}")
    if document.currency is not None:
        header.append(f"Currency: {document.currency}")
    story += [text(line) for line in header] + [Spacer(1, 6 * mm)]

    priced = document.document_type != DocumentType.DELIVERY_NOTE
    columns = ["SKU", "Description", "Qty", "Unit price", "Line total"]
    rows = [columns if priced else ["SKU", "Description", "Qty delivered"]]
    for item in document.line_items:
        row = [item.sku or "", item.description or "", str(item.quantity)]
        if priced:
            row += [str(item.unit_price), str(item.line_total)]
        rows.append(row)
    table = Table(rows, hAlign="LEFT")
    table.setStyle(
        TableStyle(
            [
                ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
                ("GRID", (0, 0), (-1, -1), 0.5, colors.grey),
                ("ALIGN", (2, 0), (-1, -1), "RIGHT"),
            ]
        )
    )
    story += [table, Spacer(1, 6 * mm)]

    if document.document_type == DocumentType.INVOICE:
        subtotal = document.total_amount - document.tax_amount + document.discount_amount
        story += [
            text(f"Subtotal: {subtotal}"),
            text(f"Discount: {document.discount_amount}"),
            text(f"VAT 20%: {document.tax_amount}"),
            text(f"Total due: {document.total_amount}"),
        ]
    elif document.document_type == DocumentType.PURCHASE_ORDER:
        story.append(text(f"Order total: {document.total_amount}"))

    story += [
        Spacer(1, 12 * mm),
        Paragraph(
            escape(f"SYNTHETIC SAMPLE - not a real document. Sample ID: {document.document_id}"),
            styles["Italic"],
        ),
    ]
    SimpleDocTemplate(
        str(path),
        pagesize=A4,
        title=title,
        author="synthetic",
        creator="generate_samples.py",
        invariant=1,  # fixed timestamps and document id, so output is byte-reproducible
    ).build(story)


FILE_NAMES = {
    DocumentType.PURCHASE_ORDER: "purchase_order.pdf",
    DocumentType.DELIVERY_NOTE: "delivery_note.pdf",
    DocumentType.INVOICE: "invoice.pdf",
}


def generate(output_dir: Path) -> None:
    for index, name in enumerate(SCENARIOS):
        truth = build_scenario(index, name)
        folder = output_dir / f"{index + 1:02d}_{name}"
        folder.mkdir(parents=True, exist_ok=True)
        for document in truth.documents:
            render_pdf(document, folder / FILE_NAMES[document.document_type])
        # Bytes, not text mode, so line endings do not depend on the platform.
        (folder / "ground_truth.json").write_bytes(
            (truth.model_dump_json(indent=2) + "\n").encode("utf-8")
        )


if __name__ == "__main__":
    generate(Path(sys.argv[1]) if len(sys.argv) > 1 else DEFAULT_OUTPUT)
