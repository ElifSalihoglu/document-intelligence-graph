"""Checks that a claimed value really is on the page it cites, on the row it belongs to.

A claim passes only if all of this holds:

1. the cited page exists and has a text layer;
2. the quote is verbatim on that page (after whitespace/case/Unicode normalization);
3. the value is a number *token* on a single page line of the quote (``50`` does not match
   ``150``, ``0.50`` or ``50%``; the line's SKU and description are blanked first so numbers
   inside them, like the ``40`` in ``M8 x 40``, do not count);
4. that same line carries the field's own label (document level) or the line item's own SKU or
   description (line level);
5. for line amounts, the column: the nearest numberless header line above the row names the
   columns (``Qty``, ``Unit price``, ``Line total``), and the value must be the number printed
   in that column's position. If the header is missing or its column count does not match the
   row, the value cannot be tied to a column and goes to review.

Outcomes: a quote that is nowhere in the PDF, a value that is not in its quote, a row that
belongs to something else, or a number from another column is CRITICAL (fabricated or wrong).
Anything that merely cannot be tied down (no text layer, no label, no usable header, wrong
page) is a WARNING. Known limit: labels and headers are English keywords (plus a few Turkish).
"""

import re
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from document_intelligence.guardrails.models import Severity
from document_intelligence.guardrails.pdf_text import PdfText, normalize

# A whole number token: not part of a word/SKU/date ("M8", "BR-3300", "2026-02-18"), not a
# percentage. Thousands separators are accepted only as "1,234.50".
_NUMBER = re.compile(r"(?<![\w.,-])(\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+(?:\.\d+)?)(?![\w-])(?!\s*%)")
_NOT_A_TOTAL = re.compile(r"sub[\s-]?total|line\s+total|total\s+(?:qty|quantity)")

Matcher = Callable[[str], bool]


@dataclass(frozen=True)
class Verdict:
    """``code`` is None when verified."""

    code: str | None = None
    severity: Severity = Severity.INFO
    row: tuple[int, int] | None = None  # (page index, line index) of the supporting line


VERIFIED = Verdict()


def _fail(code: str, severity: Severity = Severity.CRITICAL) -> Verdict:
    return Verdict(code, severity)


def numbers(line: str) -> list[Decimal]:
    return [Decimal(m.replace(",", "")) for m in _NUMBER.findall(line)]


def term(text: str) -> Matcher:
    """Matches a whole word or phrase in a normalized line."""
    pattern = re.compile(rf"(?<!\w){re.escape(normalize(text))}(?!\w)")
    return lambda line: bool(pattern.search(line))


def keywords(words: Sequence[str], ignoring: re.Pattern[str] | None = None) -> Matcher:
    def match(line: str) -> bool:
        if ignoring:
            line = ignoring.sub(" ", line)
        return any(re.search(rf"(?<!\w){re.escape(w)}", line) for w in words)

    return match


def any_of(*matchers: Matcher) -> Matcher:
    return lambda line: any(m(line) for m in matchers)


# Labels of the document-level amounts. ``own`` ties a value to its row; the other fields'
# labels (and "subtotal") are the ``foreign`` ones that reveal a value taken from a wrong row.
_TOTAL = keywords(("total", "amount due", "balance due", "toplam"), ignoring=_NOT_A_TOTAL)
_TAX = keywords(("vat", "tax", "kdv"))
_DISCOUNT = keywords(("discount", "rebate", "iskonto"))
_SUBTOTAL = keywords(("subtotal", "sub-total", "sub total"))
DOCUMENT_LABELS: dict[str, tuple[Matcher, Matcher]] = {
    "total_amount": (_TOTAL, any_of(_SUBTOTAL, _TAX, _DISCOUNT)),
    "tax_amount": (_TAX, any_of(_SUBTOTAL, _DISCOUNT, _TOTAL)),
    "discount_amount": (_DISCOUNT, any_of(_SUBTOTAL, _TAX, _TOTAL)),
}


_COLUMNS = {
    "quantity": re.compile(r"(?<!\w)(qty|quantity|miktar)(?!\w)"),
    "unit_price": re.compile(r"unit\s+price|birim\s+fiyat|(?<!\w)price(?!\w)"),
    "line_total": re.compile(r"line\s+total|(?<!\w)(total|amount)(?!\w)|(?<!\w)tutar"),
}
LINE_FIELDS = tuple(_COLUMNS)


def header_columns(lines: Sequence[str], row: int) -> list[str] | None:
    """Column fields, left to right, named by the nearest numberless header above ``row``."""
    for index in range(row - 1, -1, -1):
        if numbers(lines[index]):
            continue  # a data row
        found = {f: m.start() for f, p in _COLUMNS.items() if (m := p.search(lines[index]))}
        if found:
            return sorted(found, key=found.__getitem__)
    return None


def verify_quote(pdf: PdfText, page_number: int, quote: str) -> tuple[Verdict, tuple[int, ...]]:
    """Is the quote verbatim on the cited page? Also returns the page lines it covers."""
    if page_number > len(pdf.pages):
        return _fail("page_out_of_range"), ()
    page = pdf.pages[page_number - 1]
    if not page.has_text:
        return _fail("page_without_text", Severity.WARNING), ()
    normalized = normalize(quote)
    rows = page.find(normalized)
    if rows is not None:
        return VERIFIED, rows
    if any(p.find(normalized) is not None for p in pdf.pages):
        return _fail("quote_on_other_page", Severity.WARNING), ()
    return _fail("quote_not_found"), ()


def verify_value(
    pdf: PdfText,
    page_number: int,
    quote: str,
    value: Decimal,
    own: Matcher | None,
    foreign: Matcher,
    blank: Sequence[str] = (),
    column: str | None = None,
    expected_row: tuple[int, int] | None = None,
) -> Verdict:
    """``column`` is set for line amounts; ``expected_row`` when several lines share an anchor."""
    verdict, rows = verify_quote(pdf, page_number, quote)
    if verdict.code:
        return verdict
    page = pdf.pages[page_number - 1]
    lines = page.lines
    blanks = [b for b in map(normalize, blank) if b]

    def countable(index: int) -> str:
        line = lines[index]
        for b in blanks:
            line = line.replace(b, " ")
        return line

    value_rows = [i for i in rows if value in numbers(countable(i))]
    if not value_rows:
        return _fail("value_not_in_quote")
    own_rows = [i for i in value_rows if own is not None and own(lines[i])]
    if not own_rows:
        if any(foreign(lines[i]) for i in rows):
            return _fail("wrong_row")
        return _fail("row_unverifiable", Severity.WARNING)
    index = own_rows[0]
    row = (page_number - 1, index)
    if expected_row is not None and row != expected_row:
        return _fail("duplicate_row_mismatch", Severity.WARNING)
    if column is not None:
        columns = header_columns(lines, index)
        tokens = numbers(countable(index))
        if columns is None or column not in columns or len(tokens) != len(columns):
            return _fail("column_unverifiable", Severity.WARNING)
        if tokens[columns.index(column)] != value:
            return _fail("wrong_column")
    return Verdict(row=row)


def rows_with(pdf: PdfText, matcher: Matcher) -> list[tuple[int, int]]:
    """(page index, line index) of every page line the matcher accepts, in reading order."""
    return [
        (p, i)
        for p, page in enumerate(pdf.pages)
        for i, line in enumerate(page.lines)
        if matcher(line)
    ]


def is_in_source(pdf: PdfText, text: str) -> bool:
    """Whole-phrase match on a page's joined text, so a value wrapped over lines still counts."""
    matches = term(text)
    return any(matches(page.joined) for page in pdf.pages)


_SYMBOLS = {"EUR": "€", "GBP": "£", "USD": "$"}


def currency_in_source(pdf: PdfText, code: str) -> bool:
    """The ISO code is printed, or its unambiguous symbol is (``€``, ``£``, ``$``)."""
    symbol = _SYMBOLS.get(code)
    return is_in_source(pdf, code) or (
        symbol is not None and any(symbol in page.joined for page in pdf.pages)
    )


_MONTHS = ("january february march april may june july august september october november "
           "december").split()  # fmt: skip
_DATE_LABELS = keywords(("date", "datum", "tarih"))


def date_verdict(pdf: PdfText, d: date) -> Verdict:
    """Is the date printed, on a line labelled as a date, in an unambiguous format?"""
    month, abbrev = _MONTHS[d.month - 1], _MONTHS[d.month - 1][:3]
    day, mon, year = d.day, d.month, d.year
    names = rf"(?:{month}|{abbrev}\.?)"
    clear = [  # one reading only: ISO, year first, or a spelled-out month
        rf"(?<!\d){year}[-/.]0?{mon}[-/.]0?{day}(?!\d)",
        rf"(?<!\d)0?{day}(?:st|nd|rd|th)?\s+(?:of\s+)?{names}[,.]?\s+{year}(?!\d)",
        rf"(?<![\w]){names}\s+0?{day}(?:st|nd|rd|th)?,?\s+{year}(?!\d)",
    ]
    numeric = [  # day-month or month-day: only unambiguous when the day cannot be a month
        rf"(?<!\d)0?{day}[-/.]0?{mon}[-/.]{year}(?!\d)",
        rf"(?<!\d)0?{mon}[-/.]0?{day}[-/.]{year}(?!\d)",
    ]
    ambiguous = day <= 12 and day != mon
    found_clear = found_numeric = False
    for page in pdf.pages:
        for line in page.lines:
            if any(re.search(p, line) for p in clear):
                found_clear = True
                if _DATE_LABELS(line):
                    return VERIFIED
            elif any(re.search(p, line) for p in numeric):
                found_numeric = True
                if _DATE_LABELS(line) and not ambiguous:
                    return VERIFIED
    if found_numeric and ambiguous and not found_clear:
        return _fail("date_ambiguous", Severity.WARNING)
    if found_clear or found_numeric:
        return _fail("date_unlabelled", Severity.WARNING)
    return _fail("not_in_source", Severity.WARNING)
