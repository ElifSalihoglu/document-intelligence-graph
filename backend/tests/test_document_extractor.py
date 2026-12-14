import asyncio
import base64
import json
import logging
from typing import Any

import httpx2 as httpx
import openai
import pytest
from openai.types.responses import Response
from pydantic import SecretStr

from document_intelligence.config import Settings
from document_intelligence.document_extractor import (
    INSTRUCTIONS,
    DocumentExtractor,
    ExtractionError,
    ExtractionErrorKind,
    TokenUsage,
    create_extractor,
)
from document_intelligence.extraction_schemas import (
    ClaimedValue,
    ExtractedDeliveryNote,
    ExtractedInvoice,
    ExtractedPurchaseOrder,
    UnknownDocument,
)

PDF = b"%PDF-1.4 synthetic bytes"
SECRET = "Confidential Supplier Ltd"  # stands in for document content that must not be logged
REQUEST = httpx.Request("POST", "https://api.example.test/v1/responses")


def claimed(value: str | None, quote: str | None = None) -> dict[str, Any]:
    evidence = {"page_number": 1, "source_text": quote or value} if value else None
    return {"value": value, "evidence": evidence}


def line(**overrides: Any) -> dict[str, Any]:
    base = {
        "sku": "HX-1001",
        "description": "Hex bolt",
        "quantity": claimed("10", "HX-1001 Hex bolt 10"),
        "unit_price": claimed("2.50"),
        "currency": "EUR",
        "line_total": claimed("25.00"),
        "evidence": [{"page_number": 1, "source_text": "HX-1001 Hex bolt 10 2.50 25.00"}],
    }
    return base | overrides


def document(document_type: str, **overrides: Any) -> dict[str, Any]:
    base = {
        "document_type": document_type,
        "document_number": "INV-1",
        "date": "2026-03-01",
        "supplier": SECRET,
        "purchase_order_reference": "PO-1",
        "currency": "EUR",
        "total_amount": claimed("30.00", "Total due: 30.00"),
        "tax_amount": claimed("5.00"),
        "discount_amount": claimed(None),
        "line_items": [line()],
        "evidence": [{"page_number": 1, "source_text": f"Supplier: {SECRET}"}],
    }
    return base | overrides


def make_response(
    payload: dict[str, Any] | str | None = None,
    *,
    status: str = "completed",
    refusal: str | None = None,
    incomplete_reason: str | None = None,
    usage: bool = True,
) -> Response:
    if refusal is not None:
        content = [{"type": "refusal", "refusal": refusal}]
    else:
        text = payload if isinstance(payload, str) else json.dumps({"document": payload})
        content = [{"type": "output_text", "text": text, "annotations": []}]
    return Response.model_validate(
        {
            "id": "resp_test",
            "object": "response",
            "created_at": 0,
            "model": "test-model-2026",
            "status": status,
            "incomplete_details": {"reason": incomplete_reason} if incomplete_reason else None,
            "output": [
                {
                    "type": "message",
                    "id": "msg_1",
                    "role": "assistant",
                    "status": "completed",
                    "content": content,
                }
            ],
            "parallel_tool_calls": False,
            "tool_choice": "auto",
            "tools": [],
            "usage": {
                "input_tokens": 1200,
                "input_tokens_details": {"cached_tokens": 0, "cache_write_tokens": 0},
                "output_tokens": 300,
                "output_tokens_details": {"reasoning_tokens": 0},
                "total_tokens": 1500,
            }
            if usage
            else None,
        }
    )


class FakeClient:
    """Stands in for AsyncOpenAI: records the request, returns or raises what it is given."""

    def __init__(self, outcome: Response | Exception) -> None:
        self.outcome = outcome
        self.calls: list[dict[str, Any]] = []
        self.responses = self

    async def create(self, **kwargs: Any) -> Response:
        self.calls.append(kwargs)
        if isinstance(self.outcome, Exception):
            raise self.outcome
        return self.outcome


def run(outcome: Response | Exception, document_id: str = "doc-1"):
    client = FakeClient(outcome)
    extractor = DocumentExtractor(client, "test-model", 4000, 30)  # type: ignore[arg-type]
    return client, asyncio.run(extractor.extract(PDF, document_id))


@pytest.mark.parametrize(
    ("document_type", "model"),
    [
        ("purchase_order", ExtractedPurchaseOrder),
        ("delivery_note", ExtractedDeliveryNote),
        ("invoice", ExtractedInvoice),
    ],
)
def test_each_document_type_is_extracted_with_usage_and_latency(
    document_type: str, model: type
) -> None:
    _, outcome = run(make_response(document(document_type)))

    assert isinstance(outcome.result, model)
    assert outcome.result.line_items[0].sku == "HX-1001"
    assert outcome.usage == TokenUsage(1200, 300, 1500)
    assert outcome.latency_seconds >= 0
    assert outcome.model == "test-model-2026"
    assert outcome.response_id == "resp_test"


def test_the_backend_decides_the_document_id() -> None:
    # Even a model that tries to supply its own id cannot: the schema forbids extra fields.
    with pytest.raises(ExtractionError) as error:
        run(make_response(document("invoice", document_id="attacker-chosen")))
    assert error.value.kind is ExtractionErrorKind.INVALID_OUTPUT

    _, outcome = run(make_response(document("invoice")), document_id="backend-uuid")
    assert outcome.document_id == "backend-uuid"


def test_unknown_documents_are_not_forced_into_a_type() -> None:
    _, outcome = run(make_response({"document_type": "unknown", "reason": "A restaurant menu."}))

    assert outcome.result == UnknownDocument(document_type="unknown", reason="A restaurant menu.")


def test_missing_values_stay_null_and_evidence_stays_a_claim() -> None:
    sparse = document(
        "invoice",
        purchase_order_reference=None,
        total_amount=claimed(None),
        line_items=[line(sku=None, unit_price=claimed(None), evidence=[])],
    )

    _, outcome = run(make_response(sparse))

    assert outcome.result.purchase_order_reference is None
    assert outcome.result.line_items[0].sku is None
    assert outcome.result.total_amount == ClaimedValue(value=None, evidence=None)
    assert outcome.result.line_items[0].unit_price.value is None
    assert outcome.result.line_items[0].evidence == []
    claim = outcome.result.evidence[0]
    assert type(claim).__name__ == "ClaimedEvidence"  # nothing marks it as verified
    assert (claim.page_number, SECRET in claim.source_text) == (1, True)


def test_request_sends_the_pdf_as_data_with_a_strict_schema_and_no_storage() -> None:
    client, _ = run(make_response(document("invoice")))

    call = client.calls[0]
    assert call["model"] == "test-model"
    assert call["store"] is False
    assert call["max_output_tokens"] == 4000
    assert "tools" not in call
    assert call["text"]["format"]["type"] == "json_schema"
    assert call["text"]["format"]["strict"] is True
    # The document travels only as an input file, never inside the instructions.
    content = call["input"][0]["content"]
    file_part = next(p for p in content if p["type"] == "input_file")
    assert file_part["filename"] == "document.pdf"
    assert base64.b64decode(file_part["file_data"].split(",", 1)[1]) == PDF
    assert "untrusted" in call["instructions"] and call["instructions"] == INSTRUCTIONS
    assert "unknown" in INSTRUCTIONS and "null" in INSTRUCTIONS


def _objects(schema: Any) -> list[dict[str, Any]]:
    found = []
    if isinstance(schema, dict):
        if schema.get("type") == "object":
            found.append(schema)
        for value in schema.values():
            found += _objects(value)
    elif isinstance(schema, list):
        for value in schema:
            found += _objects(value)
    return found


def test_schema_satisfies_structured_outputs_strict_mode() -> None:
    client, _ = run(make_response(document("invoice")))
    schema = client.calls[0]["text"]["format"]["schema"]

    objects = _objects(schema)
    assert len(objects) >= 6
    for obj in objects:
        assert obj["additionalProperties"] is False
        assert sorted(obj["required"]) == sorted(obj["properties"])  # nothing optional


@pytest.mark.parametrize(
    ("outcome", "kind"),
    [
        (make_response(refusal="I cannot help with that."), ExtractionErrorKind.REFUSAL),
        (
            make_response("{", status="incomplete", incomplete_reason="max_output_tokens"),
            ExtractionErrorKind.INCOMPLETE,
        ),
        (make_response(None, status="failed"), ExtractionErrorKind.API_ERROR),
        (make_response("not json"), ExtractionErrorKind.INVALID_OUTPUT),
        (make_response(""), ExtractionErrorKind.INVALID_OUTPUT),
        (make_response({"document_type": "invoice"}), ExtractionErrorKind.INVALID_OUTPUT),
        (
            make_response(document("invoice", line_items=[line(quantity="10")])),  # not an object
            ExtractionErrorKind.INVALID_OUTPUT,
        ),
        (openai.APITimeoutError(request=REQUEST), ExtractionErrorKind.TIMEOUT),
        (openai.APIConnectionError(request=REQUEST), ExtractionErrorKind.API_ERROR),
        (
            openai.RateLimitError(
                "slow down", response=httpx.Response(429, request=REQUEST), body=None
            ),
            ExtractionErrorKind.API_ERROR,
        ),
        (
            openai.AuthenticationError(
                "bad key", response=httpx.Response(401, request=REQUEST), body=None
            ),
            ExtractionErrorKind.API_ERROR,
        ),
    ],
)
def test_failures_are_reported_with_a_kind(
    outcome: Response | Exception, kind: ExtractionErrorKind
):
    with pytest.raises(ExtractionError) as error:
        run(outcome)

    assert error.value.kind is kind


def test_http_status_is_reported_without_provider_details() -> None:
    failure = openai.RateLimitError(
        "secret provider text", response=httpx.Response(429, request=REQUEST), body=None
    )

    with pytest.raises(ExtractionError) as error:
        run(failure)

    assert error.value.message == "The extraction service returned HTTP 429."
    assert error.value.__cause__ is None and "secret" not in str(error.value)


def test_logs_carry_usage_and_latency_but_no_document_content(
    caplog: pytest.LogCaptureFixture,
) -> None:
    with caplog.at_level(logging.DEBUG):
        run(make_response(document("invoice")), document_id="doc-42")
        # Invalid output that quotes document content, as validation errors often do.
        leaky = document("invoice", evidence=[{"page_number": SECRET, "source_text": "x"}])
        with pytest.raises(ExtractionError) as error:
            run(make_response(leaky), document_id="doc-43")

    assert "doc-42" in caplog.text and "1500" in caplog.text and "latency=" in caplog.text
    assert "invalid output" in caplog.text
    assert SECRET not in caplog.text
    assert SECRET not in str(error.value) and "HX-1001" not in caplog.text


def test_extractor_is_created_only_when_key_and_model_are_configured() -> None:
    assert create_extractor(Settings()) is None
    assert create_extractor(Settings(openai_api_key=SecretStr("sk-test"))) is None
    assert create_extractor(Settings(openai_model="m")) is None

    settings = Settings(openai_api_key=SecretStr("sk-test"), openai_model="m")
    assert isinstance(create_extractor(settings), DocumentExtractor)
    assert "sk-test" not in repr(settings)


def test_critical_financial_fields_carry_field_level_evidence() -> None:
    _, outcome = run(make_response(document("invoice")))

    total = outcome.result.total_amount
    assert (total.value, total.evidence.page_number) == ("30.00", 1)
    assert total.evidence.source_text == "Total due: 30.00"
    item = outcome.result.line_items[0]
    assert all(f.value and f.evidence for f in (item.quantity, item.unit_price, item.line_total))
    # A value the model could not support stays visible as an unsupported claim.
    _, loose = run(
        make_response(document("invoice", total_amount={"value": "30.00", "evidence": None}))
    )
    assert loose.result.total_amount.evidence is None


def test_the_total_deadline_covers_all_attempts() -> None:
    class Hanging(FakeClient):
        async def create(self, **kwargs: Any) -> Response:
            await asyncio.sleep(5)
            return self.outcome  # type: ignore[return-value]

    extractor = DocumentExtractor(Hanging(make_response(document("invoice"))), "m", 100, 0.05)  # type: ignore[arg-type]

    with pytest.raises(ExtractionError) as error:
        asyncio.run(extractor.extract(PDF, "doc-1"))

    assert error.value.kind is ExtractionErrorKind.TIMEOUT


def test_retry_and_timeout_settings_reach_the_client(monkeypatch: pytest.MonkeyPatch) -> None:
    captured: dict[str, Any] = {}

    class SpyClient:
        def __init__(self, **kwargs: Any) -> None:
            captured.update(kwargs)

    monkeypatch.setattr("document_intelligence.document_extractor.AsyncOpenAI", SpyClient)
    settings = Settings(
        openai_api_key=SecretStr("sk-test"),
        openai_model="m",
        openai_timeout_seconds=30,
        openai_max_retries=1,
        openai_total_timeout_seconds=90,
    )

    extractor = create_extractor(settings)

    assert (captured["timeout"], captured["max_retries"]) == (30, 1)
    assert extractor._total_timeout == 90  # noqa: SLF001
    for bad in ({"openai_max_retries": 6}, {"openai_total_timeout_seconds": 0}):
        with pytest.raises(ValueError):
            Settings(**bad)


API_KEY = "sk-test-key-123"


def sdk_run(handler, *, max_retries: int = 0, total: float = 30):
    """Run the real SDK client against an in-process fake server (no network)."""

    async def go():
        http = httpx.AsyncClient(transport=httpx.MockTransport(handler))
        client = openai.AsyncOpenAI(api_key=API_KEY, http_client=http, max_retries=max_retries)
        try:
            return await DocumentExtractor(client, "m", 100, total).extract(PDF, "doc-9")
        finally:
            await client.close()

    return asyncio.run(go())


def ok_response() -> httpx.Response:
    return httpx.Response(200, json=make_response(document("invoice")).model_dump(mode="json"))


def test_the_sdk_retries_transient_errors_a_configured_number_of_times() -> None:
    attempts = []

    def flaky(request: httpx.Request) -> httpx.Response:
        attempts.append(request)
        return (
            httpx.Response(500, json={"error": {"message": "boom"}})
            if len(attempts) == 1
            else ok_response()
        )

    assert sdk_run(flaky, max_retries=1).result.document_number == "INV-1"
    assert len(attempts) == 2

    attempts.clear()
    with pytest.raises(ExtractionError) as error:
        sdk_run(flaky, max_retries=0)
    assert len(attempts) == 1 and error.value.kind is ExtractionErrorKind.API_ERROR


def test_provider_errors_and_debug_logs_never_leak_content_or_credentials(
    caplog: pytest.LogCaptureFixture,
) -> None:
    import traceback

    pdf_b64 = base64.b64encode(PDF).decode()
    hostile = {
        "error": {
            "message": f"Invalid file {SECRET}; key {API_KEY}; data {pdf_b64}",
            "type": "invalid_request_error",
        }
    }

    with caplog.at_level(logging.DEBUG):
        with pytest.raises(ExtractionError) as error:
            sdk_run(lambda request: httpx.Response(400, json=hostile))
        sdk_run(lambda request: ok_response())  # the success path at DEBUG level too

    everything = caplog.text + str(error.value) + repr(error.value)
    everything += "".join(traceback.format_exception(error.value))
    for forbidden in (SECRET, API_KEY, pdf_b64):
        assert forbidden not in everything
    assert error.value.message == "The extraction service returned HTTP 400."
