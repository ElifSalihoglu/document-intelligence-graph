"""Text of a PDF's text layer, bounded and normalized, with quote lookup.

OCR is out of scope: a PDF without a text layer yields no usable text and is sent to review.
"""

import multiprocessing
import time
import unicodedata
from dataclasses import dataclass
from io import BytesIO
from multiprocessing.connection import Connection
from typing import Any

from pypdf import PdfReader

MIN_TEXT_CHARS = 20  # alphanumeric characters in the whole document

# Zero-width and bidirectional control characters, and the soft hyphen.
HIDDEN_CHARS = "​‌‍‎‏⁠﻿‪‫‬‭‮"
HIDDEN_CHARS += "⁦⁧⁨⁩­"
_HIDDEN = dict.fromkeys(map(ord, HIDDEN_CHARS))


class PdfUnreadable(Exception):
    """The PDF cannot be parsed or is encrypted; ``code`` is ``corrupt`` or ``encrypted``."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


class PdfLimitExceeded(Exception):
    """``code`` is ``pages``, ``text_size`` or ``parse_time``."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


def normalize(text: str) -> str:
    """Compatibility-fold, drop hidden characters, casefold, collapse whitespace."""
    return " ".join(unicodedata.normalize("NFKC", text).translate(_HIDDEN).casefold().split())


@dataclass(frozen=True)
class Page:
    raw: str
    lines: tuple[str, ...]  # normalized, non-empty
    joined: str
    spans: tuple[tuple[int, int], ...]

    @property
    def has_text(self) -> bool:
        return any(c.isalnum() for c in self.joined)

    def find(self, quote: str) -> tuple[int, ...] | None:
        """Indexes of the lines a (normalized) quote overlaps, or None if it is not on the page.

        The quote may span several lines: line breaks are whitespace for the comparison.
        """
        if not quote:
            return None
        start = self.joined.find(quote)
        if start < 0:
            return None
        end = start + len(quote)
        return tuple(i for i, (s, e) in enumerate(self.spans) if s < end and e > start)


@dataclass(frozen=True)
class PdfText:
    pages: tuple[Page, ...]

    @property
    def alnum_chars(self) -> int:
        return sum(c.isalnum() for page in self.pages for c in page.joined)

    @property
    def has_text_layer(self) -> bool:
        return self.alnum_chars >= MIN_TEXT_CHARS


def _page(raw: str) -> Page:
    lines = tuple(n for line in raw.splitlines() if (n := normalize(line)))
    spans, position = [], 0
    for line in lines:
        spans.append((position, position + len(line)))
        position += len(line) + 1  # the joining space
    return Page(raw, lines, " ".join(lines), tuple(spans))


def _extract(pdf: bytes, max_pages: int, max_chars: int, deadline: float | None) -> list[str]:
    """Raw text of every page; raises PdfUnreadable or PdfLimitExceeded."""
    try:
        reader = PdfReader(BytesIO(pdf))
        if reader.is_encrypted:
            raise PdfUnreadable("encrypted")
        count = len(reader.pages)
        if count == 0:
            raise PdfUnreadable("corrupt")
        if count > max_pages:
            raise PdfLimitExceeded("pages")
        pages, total = [], 0
        for index in range(count):
            raw = reader.pages[index].extract_text()
            total += len(raw)
            if total > max_chars:
                raise PdfLimitExceeded("text_size")
            if deadline is not None and time.monotonic() > deadline:
                raise PdfLimitExceeded("parse_time")
            pages.append(raw)
    except (PdfUnreadable, PdfLimitExceeded):
        raise
    except Exception:  # the parser raises many types on hostile input
        raise PdfUnreadable("corrupt") from None
    return pages


def _worker(conn: Connection, pdf: bytes, max_pages: int, max_chars: int) -> None:
    """Child process entry point: parse, send ``(kind, payload)``, never raise."""
    try:
        message: tuple[str, Any] = ("ok", _extract(pdf, max_pages, max_chars, None))
    except PdfUnreadable as error:
        message = ("unreadable", error.code)
    except PdfLimitExceeded as error:
        message = ("limit", error.code)
    except BaseException:  # includes MemoryError
        message = ("unreadable", "corrupt")
    try:
        conn.send(message)
    finally:
        conn.close()


def _extract_isolated(pdf: bytes, max_pages: int, max_chars: int, timeout: float) -> list[str]:
    """Parse in a separate process that is killed after ``timeout`` seconds.

    A single hostile page can take many seconds and hundreds of MB inside the parser, and
    nothing in-process can interrupt it. A child process can be killed, and its memory goes
    back to the OS with it. (Windows has no portable per-process memory cap without a new
    dependency, so memory is bounded by the byte, page and time limits, not by a quota.)
    """
    context = multiprocessing.get_context("spawn")
    receiver, sender = context.Pipe(duplex=False)
    process = context.Process(target=_worker, args=(sender, pdf, max_pages, max_chars), daemon=True)
    process.start()
    sender.close()
    try:
        if not receiver.poll(timeout):
            raise PdfLimitExceeded("parse_time")
        kind, payload = receiver.recv()
    except EOFError:  # the child died without answering (e.g. killed for memory)
        raise PdfUnreadable("worker_crashed") from None
    finally:
        receiver.close()
        if process.is_alive():
            process.kill()
        process.join()
        process.close()
    if kind == "ok":
        return payload
    raise (PdfLimitExceeded if kind == "limit" else PdfUnreadable)(payload)


def load_pdf_text(
    pdf: bytes,
    max_pages: int,
    max_chars: int,
    timeout: float = 10.0,
    isolate: bool = True,
) -> PdfText:
    if isolate:
        pages = _extract_isolated(pdf, max_pages, max_chars, timeout)
    else:  # only checks the time between pages; a single hostile page is not interrupted
        pages = _extract(pdf, max_pages, max_chars, time.monotonic() + timeout)
    return PdfText(tuple(_page(raw) for raw in pages))
