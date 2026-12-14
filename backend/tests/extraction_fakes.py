"""Stand-ins for the external boundaries (Neo4j, OpenAI) of the extraction service."""

import asyncio
from datetime import timedelta
from pathlib import Path
from uuid import UUID, uuid4

from document_intelligence.document_extractor import ExtractionOutcome, TokenUsage
from document_intelligence.extraction_models import (
    ExtractionRecord,
    ExtractionResult,
    ExtractionStatus,
    claim_decision,
)
from document_intelligence.extraction_repository import iso, now_utc
from document_intelligence.extraction_service import ExtractionService
from document_intelligence.guardrails import Decision, GuardrailEngine, GuardrailLimits


class FakeExtractor:
    def __init__(self, result=None, error: Exception | None = None, gate=None) -> None:
        self.result, self.error, self.gate = result, error, gate
        self.calls = 0

    async def extract(self, pdf: bytes, document_id: str) -> ExtractionOutcome:
        self.calls += 1
        if self.gate is not None:
            await self.gate.wait()
        if self.error is not None:
            raise self.error
        return ExtractionOutcome(
            document_id=document_id,
            model="test-model-2026",
            result=self.result,
            usage=TokenUsage(1200, 300, 1500),
            latency_seconds=1.5,
            response_id="resp_test",
        )


class FakeExtractionRepository:
    """Same claim rules as the Neo4j one (``claim_decision``); atomic because it never awaits."""

    def __init__(self, max_attempts: int = 3) -> None:
        self.max_attempts = max_attempts
        self.documents: set[UUID] = set()
        self.nodes: dict[UUID, dict] = {}
        self.finish_failures = 0  # how many finish() calls raise before one works

    async def claim(self, file_id, run_id, lease_seconds, force=False):
        if file_id not in self.documents:
            return "no_document", None
        node = self.nodes.setdefault(file_id, {"status": "NEW", "attempt": 0, "result": None})
        now = now_utc()
        lease = node.get("lease")
        decision = claim_decision(
            node["status"], node["attempt"], iso(lease) if lease else None, iso(now), force,
            self.max_attempts,
        )  # fmt: skip
        if decision != "claim":
            return decision, self._record(file_id)
        node |= {
            "status": ExtractionStatus.PROCESSING, "run_id": run_id, "attempt": node["attempt"] + 1,
            "started_at": now, "lease": now + timedelta(seconds=lease_seconds), "result": None,
            "trusted": False,
        }  # fmt: skip
        return "claimed", self._record(file_id)

    async def finish(self, file_id, run_id, result: ExtractionResult) -> bool:
        if self.finish_failures:
            self.finish_failures -= 1
            raise RuntimeError("database down")
        node = self.nodes.get(file_id)
        if not node or node.get("run_id") != run_id or node["status"] != "processing":
            return False
        trusted = result.decision is Decision.ACCEPTED
        node |= {"status": result.status, "result": result, "trusted": trusted}
        return True

    async def get(self, file_id):
        return self._record(file_id) if file_id in self.nodes else None

    def expire(self, file_id: UUID) -> None:
        self.nodes[file_id]["lease"] = now_utc() - timedelta(seconds=1)

    def _record(self, file_id: UUID) -> ExtractionRecord:
        node = self.nodes[file_id]
        result = node["result"].model_dump() if node["result"] else {"status": node["status"]}
        return ExtractionRecord(
            document_id=file_id, attempt=node["attempt"], started_at=node["started_at"],
            lease_expires_at=node["lease"],
            stale=node["status"] == "processing" and node["lease"] < now_utc(), **result,
        )  # fmt: skip


def make_service(
    tmp_path: Path, extractor: FakeExtractor, repository=None, max_concurrency: int = 2
) -> tuple[ExtractionService, FakeExtractionRepository]:
    repository = repository or FakeExtractionRepository()
    engine = GuardrailEngine(GuardrailLimits(isolate_parsing=False))
    service = ExtractionService(extractor, engine, repository, tmp_path, 300, max_concurrency)  # type: ignore[arg-type]
    return service, repository


def add_document(tmp_path: Path, repository: FakeExtractionRepository, pdf: bytes) -> UUID:
    file_id = uuid4()
    (tmp_path / f"{file_id}.pdf").write_bytes(pdf)
    repository.documents.add(file_id)
    return file_id


async def settle(service: ExtractionService) -> None:
    await asyncio.gather(*tasks_of(service), return_exceptions=True)


def tasks_of(service: ExtractionService, file_id: UUID | None = None) -> list[asyncio.Task]:
    return [t for owner, t in service._tasks.values() if file_id in (None, owner)]
