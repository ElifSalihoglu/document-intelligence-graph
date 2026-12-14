"""Extraction runs stored as ``Extraction`` nodes in Neo4j, one per document.

``(:UploadedFile)-[:HAS_EXTRACTION]->(:Extraction)``. Deleting the file deletes the node
(see ``UploadRepository.delete``). The ``:Trusted`` label is set only while the guardrail
decision is ACCEPTED, so graph code that matches ``:Extraction:Trusted`` can never read a
review or rejected result.

Concurrency: a run is claimed in one write transaction that first writes the node (taking its
lock), then decides from the committed state; ``run_id`` is a compare-and-set token, so a run
that was superseded (stale takeover) cannot overwrite its successor.
"""

import asyncio
import json
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

from neo4j import AsyncDriver, AsyncManagedTransaction
from neo4j.exceptions import ConstraintError

from document_intelligence.extraction_models import (
    ClaimOutcome,
    ErrorRecord,
    ExtractionRecord,
    ExtractionResult,
    ExtractionStatus,
    ExtractionSummary,
    TokenUsageRecord,
    claim_decision,
)
from document_intelligence.guardrails import Decision, GuardrailReport, GuardrailResult

_SCHEMA = (
    "CREATE CONSTRAINT extraction_file_id IF NOT EXISTS "
    "FOR (e:Extraction) REQUIRE e.file_id IS UNIQUE",
)
_CLEARED = dict.fromkeys(
    (
        "decision", "decision_reasons", "model", "response_id", "input_tokens", "output_tokens",
        "total_tokens", "extraction_latency_seconds", "guardrail_latency_ms", "duration_seconds",
        "finished_at", "error_kind", "error_message", "precheck_json", "report_json", "claims_json",
    )
)  # fmt: skip


def now_utc() -> datetime:
    return datetime.now(UTC)


def iso(moment: datetime) -> str:
    """Fixed width, so stored timestamps compare correctly as text."""
    return moment.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def _moment(text: str | None) -> datetime | None:
    return datetime.fromisoformat(text) if text else None


def _props(result: ExtractionResult) -> dict[str, Any]:
    usage, error = result.usage, result.error
    return {
        "status": result.status.value,
        "decision": result.decision.value if result.decision else None,
        "decision_reasons": result.decision_reasons,
        "model": result.model,
        "response_id": result.response_id,
        "input_tokens": usage.input_tokens if usage else None,
        "output_tokens": usage.output_tokens if usage else None,
        "total_tokens": usage.total_tokens if usage else None,
        "extraction_latency_seconds": result.extraction_latency_seconds,
        "guardrail_latency_ms": result.guardrail_latency_ms,
        "duration_seconds": result.duration_seconds,
        "finished_at": iso(result.finished_at) if result.finished_at else None,
        "error_kind": error.kind if error else None,
        "error_message": error.message if error else None,
        "precheck_json": _dump(result.precheck, lambda r: [x.model_dump(mode="json") for x in r]),
        "report_json": _dump(result.guardrails, lambda r: r.model_dump(mode="json")),
        "claims_json": _dump(result.claims, lambda c: c),
    }


def _dump(value: Any, convert) -> str | None:
    return None if value is None else json.dumps(convert(value))


def _record(node: dict[str, Any], now: datetime) -> ExtractionRecord:
    def load(key: str):
        return json.loads(node[key]) if node.get(key) else None

    precheck = load("precheck_json")
    report = load("report_json")
    lease = _moment(node["lease_expires_at"])
    status = ExtractionStatus(node["status"])
    usage = node.get("input_tokens")
    return ExtractionRecord(
        document_id=UUID(node["file_id"]),
        attempt=node["attempt"],
        started_at=_moment(node["started_at"]),
        lease_expires_at=lease,
        stale=status is ExtractionStatus.PROCESSING and lease < now,
        status=status,
        decision=Decision(node["decision"]) if node.get("decision") else None,
        decision_reasons=node.get("decision_reasons") or [],
        model=node.get("model"),
        response_id=node.get("response_id"),
        usage=TokenUsageRecord(
            input_tokens=usage,
            output_tokens=node["output_tokens"],
            total_tokens=node["total_tokens"],
        )
        if usage is not None
        else None,  # fmt: skip
        extraction_latency_seconds=node.get("extraction_latency_seconds"),
        guardrail_latency_ms=node.get("guardrail_latency_ms"),
        duration_seconds=node.get("duration_seconds"),
        finished_at=_moment(node.get("finished_at")),
        error=ErrorRecord(kind=node["error_kind"], message=node["error_message"])
        if node.get("error_kind")
        else None,  # fmt: skip
        precheck=[GuardrailResult.model_validate(r) for r in precheck] if precheck else None,
        guardrails=GuardrailReport.model_validate(report) if report else None,
        claims=load("claims_json"),
    )


# The properties the document list needs; ``claims_json`` stays in the database.
SUMMARY_PROPERTIES = (
    "status", "attempt", "started_at", "lease_expires_at", "finished_at", "decision", "model",
    "input_tokens", "output_tokens", "total_tokens", "extraction_latency_seconds",
    "guardrail_latency_ms", "duration_seconds", "error_kind", "error_message", "precheck_json",
    "report_json",
)  # fmt: skip


def summary_from_node(node: dict[str, Any], now: datetime) -> ExtractionSummary:
    """Build the light view from a stored node (any superset of ``SUMMARY_PROPERTIES``)."""
    status = ExtractionStatus(node["status"])
    lease = _moment(node.get("lease_expires_at"))
    if node.get("report_json"):
        policy = json.loads(node["report_json"])["policy"]
        failures, financial = policy["extraction_failures"], policy["financial_findings"]
    else:  # SKIPPED keeps only its pre-check
        precheck = json.loads(node["precheck_json"]) if node.get("precheck_json") else []
        failures = [check for check in precheck if check["status"] == "failed"]
        financial = []
    first = (failures or financial or [None])[0]
    tokens = node.get("input_tokens")
    return ExtractionSummary(
        status=status,
        decision=Decision(node["decision"]) if node.get("decision") else None,
        attempt=node["attempt"],
        stale=status is ExtractionStatus.PROCESSING and lease is not None and lease < now,
        started_at=_moment(node["started_at"]),
        finished_at=_moment(node.get("finished_at")),
        model=node.get("model"),
        usage=TokenUsageRecord(
            input_tokens=tokens,
            output_tokens=node["output_tokens"],
            total_tokens=node["total_tokens"],
        )
        if tokens is not None
        else None,  # fmt: skip
        extraction_latency_seconds=node.get("extraction_latency_seconds"),
        guardrail_latency_ms=node.get("guardrail_latency_ms"),
        duration_seconds=node.get("duration_seconds"),
        error=ErrorRecord(kind=node["error_kind"], message=node["error_message"])
        if node.get("error_kind")
        else None,  # fmt: skip
        extraction_failure_count=len(failures),
        financial_finding_count=len(financial),
        issue_message=first["message"] if first else None,
    )


class ExtractionRepository:
    def __init__(self, driver: AsyncDriver, max_attempts: int = 3) -> None:
        self._driver = driver
        self._max_attempts = max_attempts
        self._schema_ready = False
        self._schema_lock = asyncio.Lock()

    async def _ensure_schema(self) -> None:
        if not self._schema_ready:
            async with self._schema_lock:
                if not self._schema_ready:
                    for statement in _SCHEMA:
                        await self._driver.execute_query(statement)
                    self._schema_ready = True

    async def claim(
        self, file_id: UUID, run_id: str, lease_seconds: float, force: bool = False
    ) -> tuple[ClaimOutcome, ExtractionRecord | None]:
        """Atomically start a run unless one is current, finished, or out of retries."""
        await self._ensure_schema()
        for attempt in (1, 2):
            try:
                async with self._driver.session() as session:
                    return await session.execute_write(
                        self._claim, file_id, run_id, lease_seconds, force
                    )
            except ConstraintError:
                # Two first-time claims raced to create the node and this one lost; the node
                # exists now, so one more pass takes the lock-and-decide path.
                if attempt == 2:
                    raise
        raise AssertionError("unreachable")

    async def _claim(
        self, tx: AsyncManagedTransaction, file_id: UUID, run_id: str, lease: float,
        force: bool,
    ) -> tuple[ClaimOutcome, ExtractionRecord | None]:  # fmt: skip
        now = now_utc()
        # Writing to the node takes its lock, so concurrent claims are decided one by one,
        # each on the state the previous one committed.
        result = await tx.run(
            "MATCH (f:UploadedFile {id: $id}) "
            "MERGE (e:Extraction {file_id: $id}) ON CREATE SET e.status = 'NEW', e.attempt = 0 "
            "SET e.updated_at = $now "
            "MERGE (f)-[:HAS_EXTRACTION]->(e) "
            "RETURN properties(e) AS e",
            id=str(file_id), now=iso(now),
        )  # fmt: skip
        row = await result.single()
        if row is None:
            return "no_document", None
        node = row["e"]
        decision = claim_decision(
            node["status"],
            node["attempt"],
            node.get("lease_expires_at"),
            iso(now),
            force,
            self._max_attempts,
        )
        if decision != "claim":
            return decision, _record(node, now)
        props = _CLEARED | {
            "status": ExtractionStatus.PROCESSING.value,
            "run_id": run_id,
            "attempt": node["attempt"] + 1,
            "started_at": iso(now),
            "lease_expires_at": iso(now + timedelta(seconds=lease)),
        }
        result = await tx.run(
            "MATCH (e:Extraction {file_id: $id}) SET e += $props REMOVE e:Trusted "
            "RETURN properties(e) AS e",
            id=str(file_id), props=props,
        )  # fmt: skip
        return "claimed", _record((await result.single())["e"], now)

    async def finish(self, file_id: UUID, run_id: str, result: ExtractionResult) -> bool:
        """Store the outcome of run ``run_id``. False if it no longer owns the node
        (superseded by a retry, or the document was deleted)."""
        trusted = result.decision is Decision.ACCEPTED
        records, _, _ = await self._driver.execute_query(
            "MATCH (e:Extraction {file_id: $id, run_id: $run_id, status: 'processing'}) "
            "SET e += $props "
            "FOREACH (_ IN CASE WHEN $trusted THEN [1] ELSE [] END | SET e:Trusted) "
            "RETURN count(e) AS n",
            id=str(file_id), run_id=run_id, props=_props(result), trusted=trusted,
        )  # fmt: skip
        return records[0]["n"] == 1

    async def get(self, file_id: UUID) -> ExtractionRecord | None:
        await self._ensure_schema()
        records, _, _ = await self._driver.execute_query(
            "MATCH (e:Extraction {file_id: $id}) RETURN properties(e) AS e", id=str(file_id)
        )
        return _record(records[0]["e"], now_utc()) if records else None
