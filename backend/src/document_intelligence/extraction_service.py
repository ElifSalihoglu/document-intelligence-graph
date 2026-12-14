"""Runs extractions: PDF precheck -> model -> guardrails -> persistence.

``start`` claims the run in the database and returns at once; the work continues in a
background task (no queue, broker or extra process). Everything blocking (reading the file,
parsing the PDF) runs in a thread, so the event loop only ever awaits.

Bounds: at most ``max_concurrency`` runs at once (more is refused, not queued), at most
``max_attempts`` automatic retries, every run holds a lease that is longer than the extraction
deadline. A run whose process died is PROCESSING past its lease ("stale") and can be restarted;
the ``run_id`` it carries stops it from overwriting its successor if it was merely slow.
"""

import asyncio
import logging
import time
from pathlib import Path
from uuid import UUID, uuid4

from document_intelligence.document_extractor import DocumentExtractor, ExtractionError
from document_intelligence.extraction_models import (
    ErrorRecord,
    ExtractionRecord,
    ExtractionResult,
    ExtractionStatus,
    TokenUsageRecord,
)
from document_intelligence.extraction_repository import ExtractionRepository, now_utc
from document_intelligence.guardrails import GuardrailEngine
from document_intelligence.pdf_files import file_path

logger = logging.getLogger(__name__)

# Time for reading, parsing, the guardrails and the final write, beyond the model deadline.
LEASE_MARGIN_SECONDS = 120.0
_SAVE_ATTEMPTS = 2
_SAVE_BACKOFF_SECONDS = 0.5


class ServiceBusy(Exception):
    """Too many extractions are running."""


class ExtractionService:
    def __init__(
        self,
        extractor: DocumentExtractor,
        engine: GuardrailEngine,
        repository: ExtractionRepository,
        storage_dir: Path,
        model_deadline_seconds: float,
        max_concurrency: int,
    ) -> None:
        self._extractor = extractor
        self._engine = engine
        self._repository = repository
        self._storage_dir = storage_dir
        self._lease = model_deadline_seconds + LEASE_MARGIN_SECONDS
        self._max_concurrency = max_concurrency
        # By run id, not document id: a stale takeover can leave two live runs of one document.
        self._tasks: dict[str, tuple[UUID, asyncio.Task[None]]] = {}

    async def start(
        self, file_id: UUID, force: bool = False
    ) -> tuple[str, ExtractionRecord | None]:
        """Claim a run and schedule it. Returns the claim outcome and the stored record."""
        run_id = uuid4().hex
        outcome, record = await self._repository.claim(file_id, run_id, self._lease, force)
        if outcome != "claimed":
            return outcome, record
        if len(self._tasks) >= self._max_concurrency:
            await self._save(
                file_id,
                run_id,
                _failed("busy", "The server is at its extraction limit.", time.perf_counter()),
            )
            raise ServiceBusy
        task = asyncio.create_task(self._run(file_id, run_id), name=f"extract-{file_id}")
        self._tasks[run_id] = (file_id, task)
        task.add_done_callback(lambda _, key=run_id: self._tasks.pop(key, None))
        return outcome, record

    def cancel(self, file_id: UUID) -> None:
        """Stop the run of a document that is being deleted."""
        for owner, task in list(self._tasks.values()):
            if owner == file_id:
                task.cancel()

    async def shutdown(self) -> None:
        tasks = [task for _, task in self._tasks.values()]
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)

    async def _run(self, file_id: UUID, run_id: str) -> None:
        started = time.perf_counter()
        try:
            result = await self._extract(file_id, started)
        except asyncio.CancelledError:
            # Shutdown or deletion. Record it if the node is still ours, then stop.
            await asyncio.shield(
                self._save(file_id, run_id, _failed("cancelled", "The run was cancelled.", started))
            )
            raise
        except ExtractionError as error:
            logger.warning("Extraction %s failed: %s", file_id, error.kind.value)
            result = _failed(error.kind.value, error.message, started)
        except Exception as error:  # a bug or an unexpected infrastructure error
            # Type only: an exception message or traceback can quote document content.
            logger.error("Extraction %s crashed: %s", file_id, type(error).__name__)
            result = _failed("internal_error", "The extraction failed unexpectedly.", started)
        await self._save(file_id, run_id, result)

    async def _extract(self, file_id: UUID, started: float) -> ExtractionResult:
        document_id = str(file_id)
        try:
            pdf = await asyncio.to_thread(file_path(self._storage_dir, file_id).read_bytes)
        except FileNotFoundError:
            return _failed("file_missing", "The stored PDF is missing.", started)

        # Free checks first: a hostile or text-less PDF must never cost an API call.
        precheck = await asyncio.to_thread(self._engine.precheck_pdf, pdf)
        if not precheck.can_extract:
            return ExtractionResult(
                status=ExtractionStatus.SKIPPED,
                decision=precheck.policy.decision,
                decision_reasons=precheck.policy.reasons,
                precheck=precheck.results,
                finished_at=now_utc(),
                duration_seconds=time.perf_counter() - started,
            )

        outcome = await self._extractor.extract(pdf, document_id)
        claims = outcome.result.model_dump(mode="json")
        try:
            report = await asyncio.to_thread(
                self._engine.evaluate, outcome.result, pdf, document_id, precheck
            )
        except Exception as error:
            # The paid answer is kept, but nothing vouches for it.
            logger.error("Guardrails %s crashed: %s", file_id, type(error).__name__)
            failed = _failed("guardrails_error", "The guardrails failed unexpectedly.", started)
            failed.model, failed.claims = outcome.model, claims
            return failed
        usage = outcome.usage
        return ExtractionResult(
            status=ExtractionStatus.COMPLETED,
            decision=report.policy.decision,
            decision_reasons=report.policy.reasons,
            model=outcome.model,
            response_id=outcome.response_id,
            usage=TokenUsageRecord(
                input_tokens=usage.input_tokens,
                output_tokens=usage.output_tokens,
                total_tokens=usage.total_tokens,
            )
            if usage
            else None,  # fmt: skip
            extraction_latency_seconds=outcome.latency_seconds,
            guardrail_latency_ms=report.total_latency_ms,
            duration_seconds=time.perf_counter() - started,
            finished_at=now_utc(),
            guardrails=report,
            claims=claims,
        )

    async def _save(self, file_id: UUID, run_id: str, result: ExtractionResult) -> None:
        for attempt in range(1, _SAVE_ATTEMPTS + 1):
            try:
                if not await self._repository.finish(file_id, run_id, result):
                    logger.warning("Extraction %s no longer owns its record; not stored", file_id)
                return
            except Exception as error:
                logger.error(
                    "Storing extraction %s failed (attempt %d): %s",
                    file_id, attempt, type(error).__name__,
                )  # fmt: skip
                if attempt < _SAVE_ATTEMPTS:
                    await asyncio.sleep(_SAVE_BACKOFF_SECONDS)
        # The record stays PROCESSING and turns stale when its lease ends; a retry recovers it.


def _failed(kind: str, message: str, started: float) -> ExtractionResult:
    return ExtractionResult(
        status=ExtractionStatus.FAILED,
        error=ErrorRecord(kind=kind, message=message),
        finished_at=now_utc(),
        duration_seconds=max(0.0, time.perf_counter() - started),
    )
