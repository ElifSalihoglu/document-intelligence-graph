"""Metadata of uploaded PDFs, stored as ``UploadedFile`` nodes in Neo4j."""

from __future__ import annotations  # ``list`` is also a method name below

import asyncio
from datetime import datetime
from typing import Any
from uuid import UUID

from neo4j import AsyncDriver
from neo4j.exceptions import ConstraintError
from pydantic import BaseModel

from document_intelligence.extraction_models import ExtractionSummary
from document_intelligence.extraction_repository import (
    SUMMARY_PROPERTIES,
    now_utc,
    summary_from_node,
)

_RETURN = "f {.id, .filename, .size_bytes, .page_count, .sha256, .uploaded_at} AS file"
_SCHEMA = (
    "CREATE CONSTRAINT uploaded_file_id IF NOT EXISTS FOR (f:UploadedFile) REQUIRE f.id IS UNIQUE",
    "CREATE CONSTRAINT uploaded_file_sha256 IF NOT EXISTS "
    "FOR (f:UploadedFile) REQUIRE f.sha256 IS UNIQUE",
)


class UploadedFile(BaseModel):
    id: UUID
    filename: str
    size_bytes: int
    page_count: int
    sha256: str
    uploaded_at: datetime


class DocumentSummary(UploadedFile):
    """An uploaded file with the light view of its extraction (None: never started)."""

    extraction: ExtractionSummary | None = None


# One query: the file, and its extraction when it has a finished or running one. A claim
# that only just created the node (status NEW) is not an extraction yet.
_WITH_EXTRACTION = (
    "OPTIONAL MATCH (f)-[:HAS_EXTRACTION]->(e:Extraction) WHERE e.status <> 'NEW' "
    # Subscripts rather than ``.prop``: a property no node has yet (say, no run was ever
    # skipped) would otherwise make Neo4j log an "unknown property" notification per query.
    f"RETURN {_RETURN}, e {{{', '.join(f'{p}: e["{p}"]' for p in SUMMARY_PROPERTIES)}}} "
    "AS extraction"
)


def _document(row: Any) -> DocumentSummary:
    node = row["extraction"]
    summary = summary_from_node(node, now_utc()) if node else None
    return DocumentSummary(**row["file"], extraction=summary)


class UploadRepository:
    def __init__(self, driver: AsyncDriver) -> None:
        self._driver = driver
        self._schema_ready = False
        self._schema_lock = asyncio.Lock()

    async def _run(self, query: str, **params: Any):
        if not self._schema_ready:
            async with self._schema_lock:
                if not self._schema_ready:
                    # The unique sha256 constraint is what makes concurrent duplicate
                    # uploads safe, so nothing runs before it exists.
                    for statement in _SCHEMA:
                        await self._driver.execute_query(statement)
                    self._schema_ready = True
        return await self._driver.execute_query(query, params)

    async def create_or_get(self, file: UploadedFile) -> tuple[UploadedFile, bool]:
        """Store the metadata unless the same content (sha256) is already stored.

        Returns the stored record and whether this call created it.
        """
        data = file.model_dump(mode="json")
        data["uploaded_at"] = file.uploaded_at.strftime("%Y-%m-%dT%H:%M:%S.%fZ")
        try:
            records, _, _ = await self._run(
                "MERGE (f:UploadedFile {sha256: $sha256}) "
                "ON CREATE SET f.id = $id, f.filename = $filename, f.size_bytes = $size_bytes, "
                "f.page_count = $page_count, f.uploaded_at = $uploaded_at "
                f"RETURN {_RETURN}, f.id = $id AS created",
                **data,
            )
        except ConstraintError:
            # A concurrent upload of the same content won the race; return its record.
            records, _, _ = await self._run(
                f"MATCH (f:UploadedFile {{sha256: $sha256}}) RETURN {_RETURN}, false AS created",
                sha256=file.sha256,
            )
        return UploadedFile(**records[0]["file"]), records[0]["created"]

    async def list(self) -> list[UploadedFile]:
        records, _, _ = await self._run(
            f"MATCH (f:UploadedFile) RETURN {_RETURN} ORDER BY f.uploaded_at DESC, f.id"
        )
        return [UploadedFile(**r["file"]) for r in records]

    async def list_documents(self) -> list[DocumentSummary]:
        records, _, _ = await self._run(
            f"MATCH (f:UploadedFile) {_WITH_EXTRACTION} ORDER BY f.uploaded_at DESC, f.id"
        )
        return [_document(r) for r in records]

    async def get_document(self, file_id: UUID) -> DocumentSummary | None:
        records, _, _ = await self._run(
            f"MATCH (f:UploadedFile {{id: $id}}) {_WITH_EXTRACTION}", id=str(file_id)
        )
        return _document(records[0]) if records else None

    async def get(self, file_id: UUID) -> UploadedFile | None:
        records, _, _ = await self._run(
            f"MATCH (f:UploadedFile {{id: $id}}) RETURN {_RETURN}", id=str(file_id)
        )
        return UploadedFile(**records[0]["file"]) if records else None

    async def delete(self, file_id: UUID) -> bool:
        _, summary, _ = await self._run(
            # The extraction of the document goes with it.
            "MATCH (f:UploadedFile {id: $id}) "
            "OPTIONAL MATCH (f)-[:HAS_EXTRACTION]->(e:Extraction) "
            "DETACH DELETE e, f",
            id=str(file_id),
        )
        return summary.counters.nodes_deleted > 0
