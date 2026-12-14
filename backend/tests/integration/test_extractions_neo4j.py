"""Extraction API and persistence against a real Neo4j. OpenAI is mocked: no API call is made."""

import asyncio
import time
from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from test_document_extractor import make_response
from test_guardrails import claim, extraction_for, load, pdf_lines

from document_intelligence import main
from document_intelligence.config import ENV_FILE, Settings
from document_intelligence.document_extractor import DocumentExtractor

pytestmark = pytest.mark.integration

DOC, PDF = load("01_normal_match", "invoice")
LINES = pdf_lines(PDF)


def good() -> dict[str, Any]:
    return extraction_for(DOC, LINES).model_dump(mode="json")


def forged() -> dict[str, Any]:
    extracted = extraction_for(DOC, LINES)
    extracted.line_items[0].quantity = claim("20", "WS-2010 Imaginary part 20 0.04 0.80")
    return extracted.model_dump(mode="json")


class ScriptedClient:
    """Stands in for AsyncOpenAI: answers from ``payload`` (a callable, so tests can change it)."""

    def __init__(self) -> None:
        self.payload: Callable[[], Any] = good
        self.error: Exception | None = None
        self.delay = 0.0
        self.calls = 0
        self.responses = self

    async def create(self, **kwargs: Any):
        self.calls += 1
        await asyncio.sleep(self.delay)
        if self.error is not None:
            raise self.error
        return make_response(self.payload())


@pytest.fixture
def openai_client(monkeypatch: pytest.MonkeyPatch) -> ScriptedClient:
    scripted = ScriptedClient()
    monkeypatch.setattr(
        main,
        "create_extractor",
        lambda settings: DocumentExtractor(scripted, "test-model", 4000, 30),  # type: ignore[arg-type]
    )
    return scripted


@pytest.fixture
def client(tmp_path: Path, openai_client: ScriptedClient) -> Iterator[TestClient]:
    real = Settings(_env_file=ENV_FILE)
    if real.neo4j_password is None:
        pytest.skip("NEO4J_PASSWORD is not configured")
    settings = real.model_copy(
        update={
            "storage_dir": tmp_path / "uploads",
            "extraction_max_attempts": 3,
            "isolate_pdf_parsing": True,  # the real thing, as in Docker
        }
    )
    created: list[str] = []
    with TestClient(main.create_app(settings)) as client:
        original = client.post

        def tracking_post(*args, **kwargs):
            response = original(*args, **kwargs)
            if response.status_code == 201:
                created.append(response.json()["id"])
            return response

        client.post = tracking_post  # type: ignore[method-assign]
        yield client
        for file_id in created:  # leave any pre-existing data untouched
            client.delete(f"/documents/{file_id}")


def upload(client: TestClient) -> str:
    content = PDF + b"% " + uuid4().hex.encode() + b"\n"  # same text, its own SHA-256
    response = client.post("/documents", files={"file": ("i.pdf", content, "application/pdf")})
    assert response.status_code == 201
    return response.json()["id"]


def wait_for_result(client: TestClient, file_id: str) -> dict[str, Any]:
    for _ in range(300):
        body = client.get(f"/documents/{file_id}/extraction").json()
        if body["status"] != "processing":
            return body
        time.sleep(0.05)
    raise AssertionError("the extraction did not finish")


def cypher(client: TestClient, query: str, **params: Any) -> list[dict[str, Any]]:
    async def run() -> list[dict[str, Any]]:
        records, _, _ = await client.app.state.neo4j_driver.execute_query(query, params)
        return [r.data() for r in records]

    return client.portal.call(run)


def node(client: TestClient, file_id: str) -> dict[str, Any] | None:
    rows = cypher(
        client,
        "MATCH (e:Extraction {file_id: $id}) RETURN properties(e) AS p, labels(e) AS labels",
        id=file_id,
    )
    return rows[0] if rows else None


def test_accepted_extraction_is_persisted_and_marked_trusted(
    client: TestClient, openai_client: ScriptedClient
) -> None:
    file_id = upload(client)

    started = client.post(f"/documents/{file_id}/extract")
    body = wait_for_result(client, file_id)

    assert started.status_code == 202
    assert (body["status"], body["decision"], body["attempt"]) == ("completed", "accepted", 1)
    stored = node(client, file_id)
    assert "Trusted" in stored["labels"]
    props = stored["p"]
    assert props["status"] == "completed" and props["decision"] == "accepted"
    assert props["model"] == "test-model-2026" and props["total_tokens"] == 1500
    assert props["extraction_latency_seconds"] > 0 and props["guardrail_latency_ms"] > 0
    assert props["finished_at"] > props["started_at"]
    # The report survives a round trip through the database unchanged.
    assert client.get(f"/documents/{file_id}/extraction").json() == body
    assert body["guardrails"]["verified_document"]["document_number"] == DOC.document_number

    again = client.post(f"/documents/{file_id}/extract")  # no second paid call
    assert again.status_code == 200 and openai_client.calls == 1


def test_only_an_accepted_result_carries_the_trusted_label(
    client: TestClient, openai_client: ScriptedClient
) -> None:
    file_id = upload(client)
    openai_client.payload = forged
    client.post(f"/documents/{file_id}/extract")
    rejected = wait_for_result(client, file_id)
    assert (rejected["status"], rejected["decision"]) == ("completed", "rejected")
    assert "Trusted" not in node(client, file_id)["labels"]

    openai_client.payload = good
    client.post(f"/documents/{file_id}/extract?force=true")
    assert wait_for_result(client, file_id)["decision"] == "accepted"
    assert "Trusted" in node(client, file_id)["labels"]

    openai_client.payload = forged  # a later, worse run must withdraw the trust
    client.post(f"/documents/{file_id}/extract?force=true")
    assert wait_for_result(client, file_id)["attempt"] == 3
    assert "Trusted" not in node(client, file_id)["labels"]


def test_concurrent_requests_start_exactly_one_extraction(
    client: TestClient, openai_client: ScriptedClient
) -> None:
    file_id = upload(client)
    openai_client.delay = 0.5

    with ThreadPoolExecutor(8) as pool:
        responses = list(pool.map(lambda _: client.post(f"/documents/{file_id}/extract"), range(8)))
    body = wait_for_result(client, file_id)

    assert {r.status_code for r in responses} <= {200, 202}
    assert openai_client.calls == 1 and body["attempt"] == 1
    assert cypher(
        client, "MATCH (e:Extraction {file_id: $id}) RETURN count(e) AS n", id=file_id
    ) == [{"n": 1}]


def test_failures_are_stored_and_retries_are_bounded(
    client: TestClient, openai_client: ScriptedClient
) -> None:
    import httpx2 as httpx
    import openai

    request = httpx.Request("POST", "https://api.example.test/v1/responses")
    openai_client.error = openai.InternalServerError(
        "boom", response=httpx.Response(500, request=request), body=None
    )
    file_id = upload(client)

    for attempt in (1, 2, 3):
        client.post(f"/documents/{file_id}/extract")
        body = wait_for_result(client, file_id)
        assert (body["status"], body["attempt"]) == ("failed", attempt)
    refused = client.post(f"/documents/{file_id}/extract")

    assert body["error"]["kind"] == "api_error" and body["decision"] is None
    assert refused.status_code == 409 and openai_client.calls == 3
    openai_client.error = None
    assert client.post(f"/documents/{file_id}/extract?force=true").status_code == 202
    assert wait_for_result(client, file_id)["decision"] == "accepted"


def test_a_stale_run_is_taken_over_and_the_old_run_cannot_overwrite(client: TestClient) -> None:
    file_id = upload(client)
    repository = client.app.state.extractions

    async def scenario() -> tuple:
        first = await repository.claim(UUID(file_id), "run-a", 300)
        live = await repository.claim(UUID(file_id), "run-x", 300)
        await client.app.state.neo4j_driver.execute_query(
            "MATCH (e:Extraction {file_id: $id}) SET e.lease_expires_at = $past",
            id=file_id,
            past="2000-01-01T00:00:00.000000Z",
        )
        stale = await repository.get(UUID(file_id))
        second = await repository.claim(UUID(file_id), "run-b", 300)
        from document_intelligence.extraction_models import ExtractionResult, ExtractionStatus

        result = ExtractionResult(status=ExtractionStatus.COMPLETED)
        late = await repository.finish(UUID(file_id), "run-a", result)
        on_time = await repository.finish(UUID(file_id), "run-b", result)
        return first, live, stale, second, late, on_time

    first, live, stale, second, late, on_time = client.portal.call(scenario)

    assert first[0] == "claimed" and live[0] == "in_progress"
    assert stale.stale is True
    assert second[0] == "claimed" and second[1].attempt == 2
    assert (late, on_time) == (False, True)


def test_claims_race_on_the_database_has_one_winner(client: TestClient) -> None:
    file_id = upload(client)
    repository = client.app.state.extractions

    async def race() -> list[str]:
        outcomes = await asyncio.gather(
            *(repository.claim(UUID(file_id), f"run-{i}", 300) for i in range(12))
        )
        return [o for o, _ in outcomes]

    outcomes = client.portal.call(race)

    assert sorted(outcomes) == ["claimed"] + ["in_progress"] * 11


def test_deleting_the_document_removes_its_extraction(
    client: TestClient, openai_client: ScriptedClient
) -> None:
    file_id = upload(client)
    client.post(f"/documents/{file_id}/extract")
    wait_for_result(client, file_id)
    assert node(client, file_id) is not None

    assert client.delete(f"/documents/{file_id}").status_code == 204

    assert node(client, file_id) is None
    assert client.get(f"/documents/{file_id}/extraction").status_code == 404
    assert client.post(f"/documents/{file_id}/extract").status_code == 404


def test_deleting_a_document_mid_run_leaves_no_extraction_behind(
    client: TestClient, openai_client: ScriptedClient
) -> None:
    file_id = upload(client)
    openai_client.delay = 1.0
    client.post(f"/documents/{file_id}/extract")

    assert client.delete(f"/documents/{file_id}").status_code == 204
    time.sleep(0.5)  # the cancelled run tries to record itself and finds nothing to update

    assert node(client, file_id) is None


def test_trust_is_withdrawn_while_a_forced_rerun_is_processing(
    client: TestClient, openai_client: ScriptedClient
) -> None:
    file_id = upload(client)
    client.post(f"/documents/{file_id}/extract")
    wait_for_result(client, file_id)
    assert "Trusted" in node(client, file_id)["labels"]

    openai_client.delay = 1.0
    client.post(f"/documents/{file_id}/extract?force=true")
    during = node(client, file_id)

    assert during["p"]["status"] == "processing" and "Trusted" not in during["labels"]
    assert during["p"].get("decision") is None  # the old verdict is not shown for the new run
    assert wait_for_result(client, file_id)["attempt"] == 2
    assert "Trusted" in node(client, file_id)["labels"]


def test_backend_shutdown_cancels_a_running_extraction_and_records_it(
    tmp_path: Path, openai_client: ScriptedClient
) -> None:
    real = Settings(_env_file=ENV_FILE)
    if real.neo4j_password is None:
        pytest.skip("NEO4J_PASSWORD is not configured")
    settings = real.model_copy(update={"storage_dir": tmp_path / "uploads"})
    openai_client.delay = 30  # still at the model when the backend stops

    with TestClient(main.create_app(settings)) as first:
        file_id = upload(first)
        assert first.post(f"/documents/{file_id}/extract").status_code == 202
        for _ in range(100):  # wait until the run is at the model call
            if openai_client.calls:
                break
            time.sleep(0.05)
        assert openai_client.calls == 1
        started = time.perf_counter()
    assert time.perf_counter() - started < 10  # shutdown did not wait for the model

    with TestClient(main.create_app(settings)) as second:  # a fresh backend, the same database
        try:
            body = second.get(f"/documents/{file_id}/extraction").json()
            assert (body["status"], body["error"]["kind"]) == ("failed", "cancelled")
            assert body["stale"] is False and "Trusted" not in node(second, file_id)["labels"]
            openai_client.delay = 0
            assert second.post(f"/documents/{file_id}/extract").status_code == 202  # retry works
            assert wait_for_result(second, file_id)["attempt"] == 2
        finally:
            second.delete(f"/documents/{file_id}")


class CountingDriver:
    """Delegates to the real driver and counts the queries it is asked to run."""

    def __init__(self, driver: Any) -> None:
        self.driver, self.queries = driver, 0

    async def execute_query(self, *args: Any, **kwargs: Any):
        self.queries += 1
        return await self.driver.execute_query(*args, **kwargs)


def test_the_document_list_carries_extraction_summaries_from_one_query(
    client: TestClient, openai_client: ScriptedClient
) -> None:
    untouched = upload(client)
    reviewed = upload(client)
    openai_client.payload = forged
    client.post(f"/documents/{reviewed}/extract")
    wait_for_result(client, reviewed)
    client.get("/documents")  # make sure the schema statements are out of the way

    counter = CountingDriver(client.app.state.uploads._driver)
    client.app.state.uploads._driver = counter
    listed = {d["id"]: d for d in client.get("/documents").json()}
    assert counter.queries == 1  # not one per document

    assert listed[untouched]["extraction"] is None
    summary = listed[reviewed]["extraction"]
    assert (summary["status"], summary["decision"]) == ("completed", "rejected")
    assert summary["extraction_failure_count"] >= 1 and summary["issue_message"]
    assert summary["usage"]["total_tokens"] == 1500 and summary["model"] == "test-model-2026"
    assert "claims" not in summary and "guardrails" not in summary

    detail = client.get(f"/documents/{reviewed}")
    assert detail.status_code == 200 and detail.json() == listed[reviewed]
    assert counter.queries == 2
    assert client.get(f"/documents/{untouched}").json()["extraction"] is None
    assert client.get(f"/documents/{uuid4()}").status_code == 404
