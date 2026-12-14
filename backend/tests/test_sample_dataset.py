import re
from pathlib import Path

import generate_samples as gen
import pytest
from pypdf import PdfReader

from document_intelligence.documents import DocumentType

SAMPLES = gen.DEFAULT_OUTPUT
FOLDERS = [f"{i + 1:02d}_{name}" for i, name in enumerate(gen.SCENARIOS)]
EXPECTED_CODE = {
    "normal_match": None,
    "over_invoicing": gen.FindingCode.QUANTITY_OVER_INVOICED,
    "under_delivery": gen.FindingCode.UNDER_DELIVERY,
    "over_delivery": gen.FindingCode.OVER_DELIVERY,
    "price_mismatch": gen.FindingCode.UNIT_PRICE_MISMATCH,
    "line_total_error": gen.FindingCode.LINE_TOTAL_MISMATCH,
    "missing_po_reference": gen.FindingCode.MISSING_PO_REFERENCE,
    "missing_sku": gen.FindingCode.MISSING_SKU,
}


def load_truth(folder: Path) -> gen.GroundTruth:
    return gen.GroundTruth.model_validate_json((folder / "ground_truth.json").read_bytes())


def pdf_text(path: Path) -> str:
    pages = PdfReader(path).pages
    assert len(pages) == 1
    return pages[0].extract_text()


@pytest.fixture(scope="module")
def regenerated(tmp_path_factory: pytest.TempPathFactory) -> Path:
    out = tmp_path_factory.mktemp("samples")
    gen.generate(out)
    return out


def test_committed_dataset_has_eight_scenarios_and_24_pdfs() -> None:
    assert sorted(p.name for p in SAMPLES.iterdir()) == FOLDERS
    assert len(list(SAMPLES.glob("*/*.pdf"))) == 24


@pytest.mark.parametrize("folder", FOLDERS)
def test_ground_truth_is_valid_and_has_the_expected_findings(folder: str) -> None:
    truth = load_truth(SAMPLES / folder)  # validates every document with the domain models
    code = EXPECTED_CODE[truth.scenario]

    assert [d.document_type for d in truth.documents] == list(DocumentType)
    assert [f.code for f in truth.expected_findings] == ([code] if code else [])
    # The models themselves flag exactly the arithmetic fault, and nothing in other scenarios.
    issues = [i.field for d in truth.documents for i in d.consistency_issues()]
    arithmetic = code is gen.FindingCode.LINE_TOTAL_MISMATCH
    assert issues == (["line_items[1].line_total"] if arithmetic else [])


@pytest.mark.parametrize("folder", FOLDERS)
def test_pdf_content_matches_ground_truth(folder: str) -> None:
    truth = load_truth(SAMPLES / folder)

    for document in truth.documents:
        text = pdf_text(SAMPLES / folder / gen.FILE_NAMES[document.document_type])
        lines = text.splitlines()

        assert f": {document.document_number}" in text
        assert f"Date: {document.date.isoformat()}" in lines
        assert f"Supplier: {document.supplier}" in lines
        assert f"Sample ID: {document.document_id}" in text
        # A missing reference must be absent from the page, not printed as a placeholder.
        reference = document.purchase_order_reference
        has_reference_line = any(line.startswith("PO Reference:") for line in lines)
        assert has_reference_line == (reference is not None)
        if reference is not None:
            assert f"PO Reference: {reference}" in lines

        priced = document.document_type != DocumentType.DELIVERY_NOTE
        for item in document.line_items:
            row = next(line for line in lines if item.description in line)
            # A missing SKU leaves the row without any SKU-like token.
            assert (item.sku in row) if item.sku else not re.search(r"\b[A-Z]{2}-\d{4}\b", row)
            tail = [str(item.quantity)]
            if priced:
                tail += [str(item.unit_price), str(item.line_total)]
            tokens = row.split()
            assert tokens[len(tokens) - len(tail) :] == tail
            assert " ".join(tokens[: len(tokens) - len(tail)]).endswith(item.description)

        if document.document_type == DocumentType.INVOICE:
            assert f"VAT 20%: {document.tax_amount}" in lines
            assert f"Total due: {document.total_amount}" in lines
            assert f"Currency: {document.currency}" in lines
        if document.document_type == DocumentType.PURCHASE_ORDER:
            assert f"Order total: {document.total_amount}" in lines


def test_generation_is_reproducible(regenerated: Path, tmp_path: Path) -> None:
    gen.generate(tmp_path)  # a second run must give byte-identical files

    for first in regenerated.rglob("*.*"):
        assert first.read_bytes() == (tmp_path / first.relative_to(regenerated)).read_bytes()


@pytest.mark.parametrize("folder", FOLDERS)
def test_committed_samples_match_a_fresh_generation(regenerated: Path, folder: str) -> None:
    # Ground truth is compared byte for byte; PDFs by text, since compressed streams may
    # differ between zlib builds.
    name = "ground_truth.json"
    assert (SAMPLES / folder / name).read_bytes() == (regenerated / folder / name).read_bytes()
    for pdf in gen.FILE_NAMES.values():
        assert pdf_text(SAMPLES / folder / pdf) == pdf_text(regenerated / folder / pdf)
