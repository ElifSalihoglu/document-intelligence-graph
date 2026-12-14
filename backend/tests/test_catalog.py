"""The document list/detail with extraction summaries, and /capabilities (no Neo4j, no OpenAI)."""

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from test_uploads import MAX_BYTES, FakeRepository

from document_intelligence.config import Settings
from document_intelligence.extraction_models import ExtractionStatus, ExtractionSummary
from document_intelligence.extraction_repository import iso, summary_from_node
from document_intelligence.main import create_app
from document_intelligence.upload_repository import UploadedFile
from document_intelligence.uploads import get_repository

NOW = datetime(2026, 1, 1, 12, tzinfo=UTC)


def check(message: str, status: str = "failed") -> dict:
    return {"check_id": "x", "status": status, "message": message}


def node(**overrides) -> dict:
    return {
        "status": "completed",
        "attempt": 1,
        "started_at": iso(NOW - timedelta(minutes=1)),
        "lease_expires_at": iso(NOW + timedelta(minutes=5)),
        "finished_at": iso(NOW),
        "decision": "requires_review",
        "model": "m",
        "input_tokens": 10,
        "output_tokens": 5,
        "total_tokens": 15,
        "extraction_latency_seconds": 1.5,
        "guardrail_latency_ms": 20.0,
        "duration_seconds": 2.0,
        **overrides,
    }


def report(failures: list[dict], financial: list[dict]) -> str:
    policy = {"extraction_failures": failures, "financial_findings": financial}
    return json.dumps({"policy": policy})


class TestSummaryFromNode:
    def test_counts_both_kinds_of_findings_and_reports_the_first_message(self) -> None:
        summary = summary_from_node(
            node(report_json=report([check("quote missing")], [check("a"), check("b")])), NOW
        )

        assert summary.status is ExtractionStatus.COMPLETED
        assert (summary.extraction_failure_count, summary.financial_finding_count) == (1, 2)
        assert summary.issue_message == "quote missing"
        assert summary.usage is not None and summary.usage.total_tokens == 15

    def test_a_financial_finding_is_the_message_when_nothing_failed_otherwise(self) -> None:
        summary = summary_from_node(node(report_json=report([], [check("sums differ")])), NOW)
        assert (summary.extraction_failure_count, summary.issue_message) == (0, "sums differ")

    def test_a_skipped_run_counts_its_failed_prechecks_only(self) -> None:
        precheck = json.dumps([check("no text layer"), check("fine", status="passed")])
        summary = summary_from_node(
            node(status="skipped", decision="rejected", precheck_json=precheck), NOW
        )
        assert summary.extraction_failure_count == 1
        assert summary.issue_message == "no text layer"

    def test_a_failed_run_carries_its_error_and_no_findings(self) -> None:
        summary = summary_from_node(
            node(
                status="failed", decision=None, input_tokens=None, error_kind="timeout",
                error_message="too slow",
            ),
            NOW,
        )  # fmt: skip
        assert summary.error is not None and summary.error.kind == "timeout"
        assert summary.usage is None and summary.issue_message is None

    @pytest.mark.parametrize(
        ("lease_offset", "stale"), [(timedelta(minutes=-1), True), (timedelta(minutes=1), False)]
    )
    def test_only_a_running_run_past_its_lease_is_stale(
        self, lease_offset: timedelta, stale: bool
    ) -> None:
        summary = summary_from_node(
            node(status="processing", decision=None, lease_expires_at=iso(NOW + lease_offset)),
            NOW,
        )
        assert summary.stale is stale

    def test_a_finished_run_is_never_stale_even_with_an_old_lease(self) -> None:
        old = iso(NOW - timedelta(days=1))
        assert summary_from_node(node(lease_expires_at=old), NOW).stale is False


@pytest.fixture
def repository() -> FakeRepository:
    return FakeRepository()


@pytest.fixture
def client(repository: FakeRepository, tmp_path: Path):
    app = create_app(Settings(storage_dir=tmp_path / "uploads", max_upload_bytes=MAX_BYTES))
    app.dependency_overrides[get_repository] = lambda: repository
    with TestClient(app, raise_server_exceptions=False) as client:
        yield client


def stored(repository: FakeRepository, summary: ExtractionSummary | None = None) -> UploadedFile:
    file = UploadedFile(
        id=uuid4(), filename="a.pdf", size_bytes=1, page_count=1, sha256=uuid4().hex,
        uploaded_at=datetime.now(UTC),
    )  # fmt: skip
    repository.files[file.id] = file
    if summary:
        repository.summaries[file.id] = summary
    return file


class TestDocumentEndpoints:
    def test_list_and_detail_carry_the_extraction_summary(
        self, client: TestClient, repository: FakeRepository
    ) -> None:
        summary = summary_from_node(node(report_json=report([check("x")], [])), NOW)
        with_run = stored(repository, summary)
        without = stored(repository)

        listed = {d["id"]: d for d in client.get("/documents").json()}
        assert listed[str(without.id)]["extraction"] is None
        assert listed[str(with_run.id)]["extraction"]["decision"] == "requires_review"
        assert listed[str(with_run.id)]["extraction"]["extraction_failure_count"] == 1

        detail = client.get(f"/documents/{with_run.id}").json()
        assert detail == listed[str(with_run.id)]
        assert "claims" not in json.dumps(detail)  # the summary never carries the raw output

    def test_detail_is_404_for_an_unknown_document_and_422_for_a_bad_id(
        self, client: TestClient
    ) -> None:
        assert client.get(f"/documents/{uuid4()}").status_code == 404
        assert client.get("/documents/not-a-uuid").status_code == 422


class TestCapabilities:
    def test_extraction_is_unavailable_without_a_model_or_database(
        self, client: TestClient
    ) -> None:
        body = client.get("/capabilities").json()
        assert body == {"extraction": {"available": False, "reason": "database_not_configured"}}

    def test_a_running_service_is_reported_available(self, client: TestClient) -> None:
        client.app.state.extraction_service = object()  # type: ignore[attr-defined]
        body = client.get("/capabilities").json()
        client.app.state.extraction_service = None  # shutdown would call the fake's shutdown()
        assert body == {"extraction": {"available": True, "reason": None}}

    def test_without_the_model_the_reason_is_model_not_configured(self, tmp_path: Path) -> None:
        app = create_app(Settings(storage_dir=tmp_path))
        with TestClient(app) as client:
            client.app.state.neo4j_driver = object()  # type: ignore[attr-defined]
            body = client.get("/capabilities").json()
            client.app.state.neo4j_driver = None  # let shutdown skip closing the fake
        assert body["extraction"]["reason"] == "model_not_configured"

    def test_it_never_exposes_settings(self, tmp_path: Path) -> None:
        settings = Settings(
            storage_dir=tmp_path, openai_api_key="sk-secret-value", openai_model="private-model"
        )
        with TestClient(create_app(settings)) as client:
            text = client.get("/capabilities").text
        assert "sk-secret-value" not in text and "private-model" not in text
