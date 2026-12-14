import asyncio
import time
from pathlib import Path

import pytest
from extraction_fakes import (
    FakeExtractionRepository,
    FakeExtractor,
    add_document,
    make_service,
    settle,
    tasks_of,
)
from test_guardrails import claim, extraction_for, load, make_pdf, pdf_lines

from document_intelligence.document_extractor import ExtractionError, ExtractionErrorKind
from document_intelligence.extraction_models import ExtractionStatus, claim_decision
from document_intelligence.extraction_service import ServiceBusy
from document_intelligence.guardrails import Decision

DOC, PDF = load("01_normal_match", "invoice")
LINES = pdf_lines(PDF)


def good():
    return extraction_for(DOC, LINES)


def forged():
    extracted = good()
    extracted.line_items[0].quantity = claim("20", "WS-2010 Imaginary part 20 0.04 0.80")
    return extracted


def run(coro):
    return asyncio.run(coro)


async def extract(tmp_path: Path, extractor: FakeExtractor, pdf: bytes = PDF, repository=None):
    service, repository = make_service(tmp_path, extractor, repository)
    file_id = add_document(tmp_path, repository, pdf)
    await service.start(file_id)
    await settle(service)
    return service, repository, file_id, await repository.get(file_id)


def test_accepted_extraction_is_stored_with_model_usage_latency_and_trust(tmp_path) -> None:
    extractor = FakeExtractor(good())

    _, repository, file_id, record = run(extract(tmp_path, extractor))

    assert extractor.calls == 1
    assert (record.status, record.decision) == (ExtractionStatus.COMPLETED, Decision.ACCEPTED)
    assert record.model == "test-model-2026" and record.response_id == "resp_test"
    assert record.usage.total_tokens == 1500 and record.extraction_latency_seconds == 1.5
    assert record.guardrail_latency_ms > 0 and record.finished_at and record.duration_seconds
    assert record.guardrails.verified_document is not None
    assert record.claims["document_number"] == DOC.document_number
    assert repository.nodes[file_id]["trusted"] is True


@pytest.mark.parametrize(
    ("extracted", "decision"),
    [(forged, Decision.REJECTED)],
)
def test_run_status_and_policy_decision_are_separate(extracted, decision, tmp_path) -> None:
    _, repository, file_id, record = run(extract(tmp_path, FakeExtractor(extracted())))

    assert record.status is ExtractionStatus.COMPLETED  # the work finished ...
    assert record.decision is decision  # ... and the result is not to be trusted
    assert record.guardrails.verified_document is None
    assert repository.nodes[file_id]["trusted"] is False


def test_review_result_is_not_trusted_either(tmp_path) -> None:
    extracted = good()
    extracted.line_items[0].quantity = claim("20", None)  # a value without evidence

    _, repository, file_id, record = run(extract(tmp_path, FakeExtractor(extracted)))

    assert record.decision is Decision.REQUIRES_REVIEW
    assert record.guardrails.review_candidate is not None
    assert repository.nodes[file_id]["trusted"] is False


def test_precheck_refusal_costs_no_model_call(tmp_path) -> None:
    extractor = FakeExtractor(good())

    _, _, _, record = run(extract(tmp_path, extractor, pdf=make_pdf([])))  # no text layer

    assert extractor.calls == 0
    assert record.status is ExtractionStatus.SKIPPED
    assert record.decision is Decision.REQUIRES_REVIEW
    assert "pdf.text_layer:no_text_layer" in record.decision_reasons
    assert record.precheck and record.guardrails is None


def test_extractor_errors_become_a_failed_run_without_a_decision(tmp_path) -> None:
    error = ExtractionError(ExtractionErrorKind.TIMEOUT, "The extraction service timed out.")

    _, repository, file_id, record = run(extract(tmp_path, FakeExtractor(error=error)))

    assert (record.status, record.decision) == (ExtractionStatus.FAILED, None)
    assert (record.error.kind, record.attempt) == ("timeout", 1)
    assert repository.nodes[file_id]["trusted"] is False


def test_a_guardrail_crash_keeps_the_paid_claims_but_trusts_nothing(tmp_path, monkeypatch) -> None:
    async def scenario():
        service, repository = make_service(tmp_path, FakeExtractor(good()))
        monkeypatch.setattr(service._engine, "evaluate", lambda *a, **k: 1 / 0)
        file_id = add_document(tmp_path, repository, PDF)
        await service.start(file_id)
        await settle(service)
        return await repository.get(file_id)

    record = run(scenario())

    assert record.status is ExtractionStatus.FAILED and record.error.kind == "guardrails_error"
    assert record.claims["document_number"] == DOC.document_number and record.decision is None


def test_missing_file_fails_the_run(tmp_path) -> None:
    async def scenario():
        service, repository = make_service(tmp_path, FakeExtractor(good()))
        file_id = add_document(tmp_path, repository, PDF)
        (tmp_path / f"{file_id}.pdf").unlink()
        await service.start(file_id)
        await settle(service)
        return await repository.get(file_id)

    assert run(scenario()).error.kind == "file_missing"


def test_duplicate_concurrent_requests_make_one_model_call(tmp_path) -> None:
    async def scenario():
        gate = asyncio.Event()
        extractor = FakeExtractor(good(), gate=gate)
        service, repository = make_service(tmp_path, extractor)
        file_id = add_document(tmp_path, repository, PDF)
        outcomes = await asyncio.gather(*(service.start(file_id) for _ in range(8)))
        gate.set()
        await settle(service)
        again = await service.start(file_id)
        return extractor, outcomes, again, await repository.get(file_id)

    extractor, outcomes, again, record = run(scenario())

    assert sorted(o for o, _ in outcomes) == ["claimed"] + ["in_progress"] * 7
    assert again[0] == "exists"  # finished: repeating the call does not pay again
    assert extractor.calls == 1 and record.attempt == 1


def test_concurrency_limit_refuses_instead_of_queueing(tmp_path) -> None:
    async def scenario():
        gate = asyncio.Event()
        extractor = FakeExtractor(good(), gate=gate)
        service, repository = make_service(tmp_path, extractor, max_concurrency=1)
        first, second = (add_document(tmp_path, repository, PDF) for _ in range(2))
        await service.start(first)
        with pytest.raises(ServiceBusy):
            await service.start(second)
        gate.set()
        await settle(service)
        return extractor, await repository.get(second)

    extractor, refused = run(scenario())

    assert extractor.calls == 1
    assert refused.status is ExtractionStatus.FAILED and refused.error.kind == "busy"


def test_cancellation_is_recorded_and_not_swallowed(tmp_path) -> None:
    async def scenario():
        extractor = FakeExtractor(good(), gate=asyncio.Event())  # never released
        service, repository = make_service(tmp_path, extractor)
        file_id = add_document(tmp_path, repository, PDF)
        await service.start(file_id)
        await asyncio.sleep(0.1)  # let it reach the model call
        task = tasks_of(service, file_id)[0]
        service.cancel(file_id)
        await asyncio.gather(task, return_exceptions=True)
        return task, await repository.get(file_id)

    task, record = run(scenario())

    assert task.cancelled()
    assert record.status is ExtractionStatus.FAILED and record.error.kind == "cancelled"


def test_persistence_failure_is_retried_once_then_recoverable_by_a_retry(tmp_path) -> None:
    async def scenario():
        repository = FakeExtractionRepository()
        extractor = FakeExtractor(good())
        service, _ = make_service(tmp_path, extractor, repository)
        file_id = add_document(tmp_path, repository, PDF)

        repository.finish_failures = 1  # the second attempt to store works
        await service.start(file_id)
        await settle(service)
        stored = await repository.get(file_id)

        other = add_document(tmp_path, repository, PDF)
        repository.finish_failures = 2  # the database stays down
        await service.start(other)
        await settle(service)
        lost = await repository.get(other)
        before = await service.start(other)  # still within its lease
        repository.expire(other)
        after = await service.start(other)  # stale: taken over
        await settle(service)
        return stored, lost, before, after, await repository.get(other)

    stored, lost, before, after, recovered = run(scenario())

    assert stored.status is ExtractionStatus.COMPLETED
    assert lost.status is ExtractionStatus.PROCESSING  # the result was not stored
    assert before[0] == "in_progress" and lost.stale is False
    assert after[0] == "claimed" and after[1].attempt == 2
    assert recovered.status is ExtractionStatus.COMPLETED


def test_a_superseded_run_cannot_overwrite_its_successor(tmp_path) -> None:
    async def scenario():
        gate = asyncio.Event()
        service, repository = make_service(tmp_path, FakeExtractor(good(), gate=gate))
        file_id = add_document(tmp_path, repository, PDF)
        await service.start(file_id)  # run A, slow
        repository.expire(file_id)
        await service.start(file_id)  # stale takeover: run B claims
        old = tasks_of(service, file_id)[0]
        repository.nodes[file_id]["run_id"] = "run-b"  # B owns the record from here on
        gate.set()
        await asyncio.gather(old, return_exceptions=True)
        return repository.nodes[file_id]

    node = run(scenario())

    assert node["status"] == "processing"  # A's late result was refused


def test_retries_are_bounded_and_force_goes_beyond(tmp_path) -> None:
    async def scenario():
        error = ExtractionError(ExtractionErrorKind.API_ERROR, "The service returned HTTP 500.")
        service, repository = make_service(tmp_path, FakeExtractor(error=error))
        file_id = add_document(tmp_path, repository, PDF)
        outcomes = []
        for _ in range(5):
            outcomes.append((await service.start(file_id))[0])
            await settle(service)
        forced = await service.start(file_id, force=True)
        await settle(service)
        return outcomes, forced

    outcomes, forced = run(scenario())

    assert outcomes == ["claimed"] * 3 + ["retry_limit"] * 2
    assert forced[0] == "claimed" and forced[1].attempt == 4


def test_the_event_loop_is_not_blocked_by_pdf_work(tmp_path, monkeypatch) -> None:
    async def scenario():
        service, repository = make_service(tmp_path, FakeExtractor(good()))
        original = service._engine.precheck_pdf

        def slow(pdf):
            time.sleep(0.5)  # stands in for a slow parse
            return original(pdf)

        monkeypatch.setattr(service._engine, "precheck_pdf", slow)
        file_id = add_document(tmp_path, repository, PDF)
        ticks = 0

        async def ticker():
            nonlocal ticks
            while True:
                await asyncio.sleep(0.01)
                ticks += 1

        watcher = asyncio.create_task(ticker())
        await service.start(file_id)
        await settle(service)
        watcher.cancel()
        return ticks

    assert run(scenario()) > 20  # a blocked loop would manage ~0 ticks in that half second


@pytest.mark.parametrize(
    ("status", "attempt", "lease", "force", "expected"),
    [
        ("NEW", 0, None, False, "claim"),
        ("processing", 1, "2999", False, "in_progress"),
        ("processing", 1, "2999", True, "in_progress"),  # force never steals a live run
        ("processing", 1, "2000", False, "claim"),  # stale
        ("processing", 3, "2000", False, "retry_limit"),
        ("completed", 1, "2000", False, "exists"),
        ("skipped", 1, "2000", False, "exists"),
        ("completed", 1, "2000", True, "claim"),
        ("failed", 1, "2000", False, "claim"),
        ("failed", 3, "2000", False, "retry_limit"),
        ("failed", 3, "2000", True, "claim"),
    ],
)
def test_claim_decision_table(status, attempt, lease, force, expected) -> None:
    assert claim_decision(status, attempt, lease, "2026", force, 3) == expected


def test_shutdown_cancels_every_run_and_records_it_before_returning(tmp_path) -> None:
    async def scenario():
        extractor = FakeExtractor(good(), gate=asyncio.Event())  # never released
        service, repository = make_service(tmp_path, extractor)
        ids = [add_document(tmp_path, repository, PDF) for _ in range(2)]
        for file_id in ids:
            await service.start(file_id)
        await asyncio.sleep(0.2)  # both are at the model call
        await service.shutdown()
        return service, [await repository.get(i) for i in ids]

    service, records = run(scenario())

    assert not tasks_of(service)
    assert all(r.status is ExtractionStatus.FAILED and r.error.kind == "cancelled" for r in records)


def test_a_stale_takeover_keeps_both_runs_tracked_until_each_ends(tmp_path) -> None:
    async def scenario():
        gate = asyncio.Event()
        service, repository = make_service(tmp_path, FakeExtractor(good(), gate=gate))
        file_id = add_document(tmp_path, repository, PDF)
        await service.start(file_id)
        old = tasks_of(service)[0]
        repository.expire(file_id)
        await service.start(file_id)  # takeover while the old run is still alive
        tracked = len(tasks_of(service))
        old.cancel()
        await asyncio.gather(old, return_exceptions=True)
        await asyncio.sleep(0)  # let the old run's done-callback run
        after_old = len(tasks_of(service))
        service.cancel(file_id)  # must still reach the new run
        await settle(service)
        return tracked, after_old, len(tasks_of(service))

    assert run(scenario()) == (2, 1, 0)  # the old run's end does not untrack the new one


CANARY = "Confidential Canary Trading Ltd"


@pytest.mark.parametrize(
    "scenario",
    ["rejected", "extractor_crash", "guardrail_crash", "invalid_claims"],
)
def test_claims_and_reports_never_reach_the_logs(scenario, tmp_path, caplog, monkeypatch) -> None:
    caplog.set_level("DEBUG")  # every logger, every level

    async def go():
        extracted = good()
        extracted.supplier = CANARY  # not in the PDF: rejected, with the canary in the report
        extractor = FakeExtractor(extracted)
        if scenario == "extractor_crash":
            extractor = FakeExtractor(error=RuntimeError(f"the model said {CANARY}"))
        service, repository = make_service(tmp_path, extractor)
        if scenario == "guardrail_crash":

            def crash(*a, **k):
                raise ValueError(f"cannot read {CANARY}")

            monkeypatch.setattr(service._engine, "evaluate", crash)
        if scenario == "invalid_claims":
            extracted.date = CANARY  # a conversion failure that echoes input in pydantic errors
        file_id = add_document(tmp_path, repository, PDF)
        await service.start(file_id)
        await settle(service)
        return await repository.get(file_id)

    record = run(go())

    assert record is not None and record.status is not ExtractionStatus.PROCESSING
    assert CANARY not in caplog.text
    assert "Traceback" not in caplog.text  # no traceback, whose messages could quote content
    assert any(r.name.endswith("extraction_service") for r in caplog.records) or (
        scenario in {"rejected", "invalid_claims"}  # these end normally and log nothing
    )
