"""Validated PDF storage on the local filesystem.

Files are named after a server-generated UUID, never after anything the client sent, so a
hostile filename cannot influence where a file is written.
"""

import asyncio
import hashlib
import os
import re
from dataclasses import dataclass
from pathlib import Path
from uuid import UUID

from fastapi import HTTPException, UploadFile
from pypdf import PdfReader

CHUNK_BYTES = 1024 * 1024
PART_SUFFIX = ".part"
_EOF_WINDOW = 1024  # the %%EOF marker must be within the last kilobyte (PDF spec)


class UploadRejected(HTTPException):
    """The upload is not an acceptable PDF. The detail is safe to show to the user."""


@dataclass(frozen=True)
class StoredPdf:
    path: Path
    sha256: str
    size_bytes: int
    page_count: int


def file_path(storage_dir: Path, file_id: UUID) -> Path:
    return storage_dir / f"{file_id}.pdf"


def display_name(raw: str | None) -> str:
    """A client filename reduced to a harmless label (it is metadata, never a path)."""
    name = re.split(r"[\\/]", raw or "")[-1]
    name = "".join(c for c in name if c.isprintable()).replace('"', "'").strip()
    return name[:255] or "document.pdf"


def remove_stale_parts(storage_dir: Path) -> None:
    """Delete partial uploads left behind by a crash."""
    for part in storage_dir.glob(f"*{PART_SUFFIX}"):
        part.unlink(missing_ok=True)


async def store_pdf(
    upload: UploadFile, storage_dir: Path, file_id: UUID, max_bytes: int
) -> StoredPdf:
    """Stream the upload to disk, validate it and move it into place.

    Raises UploadRejected for an unacceptable file. Nothing is left on disk unless the file
    is accepted, whatever the failure.
    """
    storage_dir.mkdir(parents=True, exist_ok=True)
    part = storage_dir / f"{file_id}{PART_SUFFIX}"
    digest = hashlib.sha256()
    size = 0
    try:
        with part.open("wb") as out:
            while chunk := await upload.read(CHUNK_BYTES):
                size += len(chunk)
                if size > max_bytes:
                    raise UploadRejected(413, f"The file is larger than {max_bytes} bytes.")
                digest.update(chunk)
                out.write(chunk)
        page_count = await asyncio.to_thread(_validate, part)
        final = file_path(storage_dir, file_id)
        os.replace(part, final)
    except BaseException:  # includes cancellation: never leave a partial file
        part.unlink(missing_ok=True)
        raise
    return StoredPdf(final, digest.hexdigest(), size, page_count)


def _validate(path: Path) -> int:
    """Return the page count of a complete, unencrypted PDF."""
    size = path.stat().st_size
    if size == 0:
        raise UploadRejected(422, "The file is empty.")
    with path.open("rb") as f:
        head = f.read(5)
        f.seek(max(0, size - _EOF_WINDOW))
        tail = f.read()
    if head != b"%PDF-":
        raise UploadRejected(415, "The file is not a PDF.")
    if b"%%EOF" not in tail:
        raise UploadRejected(422, "The PDF is incomplete or corrupt.")
    try:
        reader = PdfReader(path)
        encrypted = reader.is_encrypted
        pages = 0 if encrypted else len(reader.pages)
        if pages:
            reader.pages[0]  # parse the page tree far enough to prove it is readable
    except Exception as error:  # the parser raises many types on hostile input
        raise UploadRejected(422, "The PDF is corrupt and cannot be read.") from error
    if encrypted:
        raise UploadRejected(422, "Encrypted PDFs are not supported.")
    if pages == 0:
        raise UploadRejected(422, "The PDF has no pages.")
    return pages
