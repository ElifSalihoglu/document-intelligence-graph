# Document Intelligence Graph

Analyzes purchase orders, delivery notes and invoices with multimodal AI, builds a knowledge graph of the extracted entities, detects cross-document discrepancies, and answers questions with evidence tied back to the source documents.

## Scope

1. **Extraction**: a multimodal OpenAI model reads uploaded document images/PDFs and returns structured, schema-validated fields (parties, line items, quantities, prices, dates, references).
2. **Graph construction**: extracted entities and their relations (e.g. PO → delivery note → invoice, shared line items) are stored in Neo4j.
3. **Discrepancy detection**: deterministic rules over the graph flag mismatches such as quantity, unit price, total, or missing counterpart document.
4. **Evidence-grounded Q&A**: natural-language questions are answered from graph queries, with citations to the source document and field.
5. **Web UI**: upload documents, browse the graph, review discrepancies and ask questions.

Out of scope: custom OCR, ML-based anomaly detection, additional RAG frameworks, relational databases other than Neo4j.

## Technology Stack

| Layer | Technology |
| --- | --- |
| Backend | Python 3.13, uv, FastAPI, Pydantic, Pydantic Settings |
| AI | OpenAI API (multimodal extraction and answer generation) |
| Graph store | Neo4j Community (official Python driver) |
| Frontend | React, TypeScript, Vite, Tailwind CSS, React Router |
| Infrastructure | Docker, Docker Compose, nginx |
| Quality | Pytest, Ruff, Vitest, React Testing Library, ESLint |
| CI | GitHub Actions |

## Repository Layout

```
backend/     FastAPI application (src/document_intelligence) and tests
frontend/    React + TypeScript single-page app
data/samples/  committed synthetic sample documents (all other data/ content is git-ignored)
docker-compose.yml   Neo4j, backend and frontend services
.github/workflows/   CI pipeline
.env.example         configuration template
```

## Configuration

Copy `.env.example` to `.env` at the repository root and fill in the values. `.env` is git-ignored and shared by the backend, Docker Compose and the frontend dev server. The backend always reads that file regardless of the directory it is launched from; real environment variables take precedence.

```powershell
Copy-Item .env.example .env
```

| Variable | Used by | Description |
| --- | --- | --- |
| `LOG_LEVEL` | backend | `DEBUG`, `INFO`, `WARNING`, `ERROR` or `CRITICAL` |
| `NEO4J_URI` | backend | `bolt://` or `neo4j://` URI (`+s` / `+ssc` variants allowed) |
| `NEO4J_USER` | backend, Compose | Neo4j user |
| `NEO4J_PASSWORD` | backend, Compose | Required by Compose; optional for the backend (see `/ready`) |
| `NEO4J_TIMEOUT_SECONDS` | backend | Driver connection timeout; `/ready` adds a 1 s backstop on top (0 to 60) |
| `OPENAI_API_KEY` | backend | OpenAI API key (`SecretStr`, never logged). Extraction is unavailable without it |
| `OPENAI_MODEL` | backend | Model used for extraction; must support PDF input and Structured Outputs. No default |
| `OPENAI_TIMEOUT_SECONDS` | backend | Timeout of one attempt (default 120) |
| `OPENAI_MAX_RETRIES` | backend | SDK retries of timeouts, connection errors, 408/409/429 and 5xx (default 2, 0 to 5) |
| `OPENAI_TOTAL_TIMEOUT_SECONDS` | backend | Deadline for one extraction including all attempts and waits (default 300) |
| `OPENAI_MAX_OUTPUT_TOKENS` | backend | Output token cap per extraction (default 8000) |
| `EXTRACTION_MAX_CONCURRENCY` | backend | Extractions running at once; more are refused with `429` (default 2, 1 to 16) |
| `EXTRACTION_MAX_ATTEMPTS` | backend | Automatic attempts per document for failed or stale runs (default 3, 1 to 10) |
| `STORAGE_DIR` | backend | Directory for uploaded PDFs (default `data/uploads` in the repository; `/data/uploads`, a Docker volume, in Compose) |
| `MAX_UPLOAD_BYTES` | backend | Maximum PDF size in bytes (default 20 MiB) |
| `ISOLATE_PDF_PARSING` | backend | Parse untrusted PDFs (upload validation and guardrails) in a child process that is killed on timeout (default `true`; spawning costs roughly 1 to 2 s per PDF) |
| `PDF_PARSE_TIMEOUT_SECONDS` | backend | Deadline of that child process (default 10, up to 120) |
| `BACKEND_PORT` | Vite dev server, Compose | Backend port: the Vite proxy target and the published Compose port (default 8000) |
| `FRONTEND_PORT` | Compose | Published frontend port (default 8080) |
| `VITE_API_BASE_URL` | frontend | API base path or URL (default `/api`) |

In Compose the `OPENAI_*` and `EXTRACTION_*` variables are passed to the backend container at run time (empty by default, which disables extraction). The key is not in the image (`.env` is not copied into it) and is never logged or returned, but like every container environment variable it is visible to anyone who can run `docker inspect` on the host.

Only `VITE_`-prefixed variables reach the browser bundle. Never put secrets in a `VITE_` variable. Settings are validated at startup, and `NEO4J_PASSWORD` is handled as a `SecretStr` that never appears in responses or logs.

## Running with Docker Compose

Runs Neo4j, the backend and the frontend together. Set `NEO4J_PASSWORD` in `.env` first.

```powershell
docker compose up -d --build --wait   # build images and start; returns once every service is healthy
docker compose stop                   # stop, keeping data
```

| Service | URL (loopback only) | Image |
| --- | --- | --- |
| `frontend` | http://localhost:8080 | nginx `1.30.9-alpine` serving the Vite build, running as the unprivileged `nginx` user on container port 8080 |
| `backend` | http://localhost:8000 | `python:3.13.18-slim`, uv `0.13.10`, runs as a non-root user |
| `neo4j` | http://localhost:7474 (browser), bolt on 7687 | `neo4j:2026.11.0-community` |

- nginx forwards `/api/*` to `backend:8000` with the prefix removed, matching the Vite dev proxy. Unknown paths fall back to `index.html` for client-side routing.
- Startup order is enforced with health checks: `backend` waits for a healthy `neo4j`, and `frontend` waits for a healthy `backend`.
- Health checks: `neo4j` runs `cypher-shell`; `backend` calls `/ready`, so it is healthy only when it can reach Neo4j; `frontend` requests `/api/health` through nginx, which verifies nginx and the proxy path.
- The backend container is configured through environment variables set in `docker-compose.yml`. The root `.env` is not copied into any image.

## Backend

Requires [uv](https://docs.astral.sh/uv/); Python 3.13 is provisioned automatically. Run from `backend/`:

```powershell
uv sync --locked                                                         # install dependencies
uv run uvicorn --factory document_intelligence.main:create_app --reload  # serve on http://127.0.0.1:8000
uv run pytest -q                                                         # unit tests
uv run pytest --cov=document_intelligence --cov-report=term-missing      # unit tests with coverage
uv run pytest -m integration                                             # integration tests (needs Neo4j)
uv run ruff check .                                                      # lint
uv run ruff format --check .                                             # formatting
```

### Endpoints

| Endpoint | Description |
| --- | --- |
| `GET /health` | Liveness. Returns `{"status":"ok"}`. Never touches Neo4j or any credential. |
| `GET /ready` | Readiness. `200 {"status":"ready"}` when Neo4j answers. Otherwise `503 {"status":"unavailable","reason":"not_configured" \| "timeout" \| "unavailable"}`. Failure details are logged by exception type only. |

### PDF upload

PDFs are stored on disk under `STORAGE_DIR` as `<uuid>.pdf`; their metadata (`id`, `filename`, `size_bytes`, `page_count`, `sha256`, `uploaded_at`) is stored as `UploadedFile` nodes in Neo4j. The endpoints need Neo4j and answer `503` when it is unavailable or not configured.

| Endpoint | Description |
| --- | --- |
| `POST /documents` | Multipart upload (field `file`). `201` with the metadata. Rejected with `413` (over 20 MiB), `415` (not a PDF), `422` (empty, incomplete or corrupt, encrypted, or without pages) and `409` (identical content already stored; the body has `existing_id`). |
| `GET /documents` | All uploads, newest first, each with `extraction`: `null` if no run was ever started, otherwise a light summary (`status`, `decision`, `attempt`, `stale`, timestamps, `model`, `usage`, latencies, `error`, `extraction_failure_count`, `financial_finding_count`, `issue_message`). One Cypher query for the whole list; the claims and the guardrail report are not included. |
| `GET /documents/{id}` | One upload in the same shape. `404` for an unknown id. |
| `GET /documents/{id}/file` | The PDF, served inline. `404` for an unknown id. |
| `DELETE /documents/{id}` | Removes the metadata and the file. `204`, or `404` for an unknown id. |

Details:
- The client filename is kept only as a display label (directories and control characters removed). Files are named by a server-generated UUID and ids in URLs must be UUIDs, so no client input reaches a filesystem path.
- Duplicates are detected by SHA-256 of the content, whatever the filename. A unique constraint on `sha256` makes concurrent identical uploads store exactly one file; the others get `409`.
- The file is streamed to a temporary `.part` file, validated, then moved into place. Any failure, including a database error, removes the file. Leftover `.part` files are deleted at startup.
- Validation: `%PDF-` header, `%%EOF` near the end, parsable with `pypdf`, not encrypted, at least one page. Nothing is extracted from the content. The `pypdf` step runs in the same killable child process as the guardrails' parsing (`isolation.py`), so a hostile PDF that stalls the parser is rejected with `422` after `PDF_PARSE_TIMEOUT_SECONDS` instead of hanging the backend.
- nginx accepts request bodies up to 21 MB on `/api/`; the backend enforces the exact limit.

The Documents page uploads, lists, opens (in a new tab) and deletes PDFs, with loading, error and empty states.

### Document extraction

`document_extractor.DocumentExtractor` sends a PDF to a multimodal OpenAI model with the official SDK (Responses API, PDF as an `input_file`, Structured Outputs, `store=False`). It is called by the extraction service (see Extraction API). `create_extractor(settings)` returns `None` unless both `OPENAI_API_KEY` and `OPENAI_MODEL` are set.

- **Schemas** (`extraction_schemas.py`) are separate from the domain models: every field is required but nullable, amounts and dates are text, and the result is one of `ExtractedPurchaseOrder`, `ExtractedDeliveryNote`, `ExtractedInvoice` or `UnknownDocument` (returned instead of forcing a type).
- **Missing values** are `null`; the model is told never to guess, infer or calculate.
- **Evidence** (`page_number`, `source_text`) is kept as `ClaimedEvidence`: the model's unverified claim, not checked against the PDF. The critical amounts (document `total_amount`, `tax_amount`, `discount_amount`; line `quantity`, `unit_price`, `line_total`) are `ClaimedValue`s: a `value` with the evidence of that very value (a value without evidence is an unsupported claim). Other fields use the evidence lists of the document and of the line.
- **Document ID** is passed in by the backend; the schema has no such field and rejects extra ones.
- **Untrusted PDF**: the instructions say the PDF is data, not instructions, the model has no tools, and it can only answer in the fixed schema.
- **Retries and deadline**: the SDK client is configured explicitly (`OPENAI_MAX_RETRIES`, `OPENAI_TIMEOUT_SECONDS`) and `OPENAI_TOTAL_TIMEOUT_SECONDS` bounds the whole extraction; exceeding it is a `timeout` error.
- **Errors** raise `ExtractionError` with a `kind` (`timeout`, `api_error`, `refusal`, `incomplete`, `invalid_output`) and a message without document content or provider details.
- **Logging**: document id, model, status, latency and token usage (also returned in `ExtractionOutcome`). Document content, model output and validation error details are never logged.

Tests use a mocked client; no API call is made.

### Guardrails

`document_intelligence.guardrails` checks an extraction before it may become graph data. It is deterministic (no LLM, network, paid API or persistence of its own) and is run by the extraction service (see Extraction API). It is synchronous and CPU-bound (use `asyncio.to_thread` from async code).

- `engine.precheck_pdf(pdf)` applies the PDF checks (size, pages, text size, parse time, readable, text layer) **before** the model is called, so a hostile or text-less PDF never costs an extraction. It returns a `PdfPrecheck` (`can_extract`, `policy`, `results`).
- `engine.evaluate(extracted, pdf, document_id, precheck=None)` runs every check and returns a `GuardrailReport`. Passing the precheck reuses its parsed text, so the PDF is parsed once.

**Checks.** Each execution is recorded as a `GuardrailResult` (`check_id`, `category`, `status` passed/failed/skipped, `severity`, `field`, `code`, `message`, `latency_ms`). Messages never contain document content.

| Check | Verifies |
| --- | --- |
| `extraction.document_type` | the model classified a supported type; `unknown` is rejected |
| `limits.*` | PDF size (20 MiB), pages (20), extracted text (200,000 chars), parse time (10 s), line items (200), evidence items (1000), quote length (300), field length (500); configurable with `GuardrailLimits` |
| `pdf.readable`, `pdf.text_layer` | the PDF parses, is not encrypted, and has a text layer (no OCR) |
| `conversion.domain_model` | claims convert to the domain models; nothing is guessed or repaired: `1,234.50`, `20260218`, negative or missing required values fail, blank text counts as missing |
| `evidence.quote`, `evidence.value` | see below |
| `evidence.line_identity` | each extracted line is exactly one printed row; lines sharing a SKU/description are matched to distinct rows in reading order |
| `grounding.identifier` | document number, supplier, PO reference and SKUs appear in the PDF text |
| `grounding.date` | the date is printed on a line labelled `date`, in an unambiguous format (ISO, spelled-out month, or day-first/month-first with a day above 12) |
| `grounding.currency`, `grounding.description` | the currency code (or `€`, `£`, `$`) and each line description are printed in the PDF |
| `security.prompt_injection` | injection signals in the PDF text and in extracted strings |
| `financial.consistency` | the domain model's `consistency_issues()` |

**Evidence.** A value passes only if the cited page exists and has text, the quote is verbatim on that page (normalized for case, whitespace, Unicode and hidden characters), the value is a whole number token on one page line of the quote (`50` is not `150`, `0.50` or `50%`; SKU and description text is blanked first), and that line carries the field's own label (`Total`, `VAT`, `Discount`) or the line item's own SKU/description. For line amounts the **column** is verified too: the nearest numberless header line above the row names the columns (`Qty`, `Unit price`, `Line total`), and the value must be the number printed at that position, so a swapped quantity and unit price is caught even though both numbers are on the row. A quote that does not exist, a value that is not in its quote, a row of another field or line (e.g. `Subtotal` as the total) or a number from another column is critical. What cannot be tied down goes to review: no label, no usable header, a header whose column count differs from the row's numbers, a quote on another page, a page without text, a quote from the wrong one of several rows sharing a SKU.

**Policy** (`policy.decide`, pure and deterministic):

| Condition | Decision |
| --- | --- |
| a failed critical check: fabricated or contradicted evidence, wrong row or column, unknown identifier, `unknown` document type, size, page, text or time limit exceeded | `REJECTED` |
| any other failed check: invalid conversion, unreadable or text-less PDF, unverifiable evidence, header or column that cannot be determined, unprinted date, currency or description, injection signal | `REQUIRES_REVIEW` |
| everything passed, and every required check **and every required field** (`document_number`, `date`, `supplier`, and each line's `quantity`, `unit_price`, `line_total`, `currency` as the document type requires) passed at least once | `ACCEPTED` |

A check or field that never ran cannot lead to `ACCEPTED`. Financial inconsistencies (`PolicyDecision.financial_findings`) are listed apart from extraction failures (`PolicyDecision.extraction_failures`) and never change the decision: a faithfully extracted invoice with a wrong line total is accepted, with a finding.

**Data contract.** Only `GuardrailReport.verified_document` is graph data, and the model validator allows it only when the decision is `ACCEPTED`. `review_candidate` is for a human and exists only for `REQUIRES_REVIEW`; a `REJECTED` report carries no document.

**PDF parsing risk.** Measured with pypdf 7.3.1: a 23 KB PDF with one page of many small text operations took about 14 s and 250 MB before pypdf's own limit stopped it, and nothing in-process can interrupt that. So by default (`isolate_parsing=True`) the PDF is parsed in a child process (`multiprocessing`, `spawn`) that is killed after `parse_timeout_seconds` (`limits.parse_time`, rejected); its memory returns to the OS with it. A child that dies without answering is `pdf.readable:worker_crashed` (review). Spawning costs roughly a second per PDF. With `isolate_parsing=False` the time is only checked between pages and a single hostile page is not interrupted.

**Limitations.**
- The injection patterns are a tripwire, not a security guarantee: paraphrases, other languages and split text evade them, and a hit only means review. The protection that matters is structural (no model tools, fixed schema) plus the evidence check.
- Memory is bounded by the byte, page and time limits and by killing the child, not by a quota: Windows has no portable per-process memory cap without a new dependency. A hostile PDF can still use hundreds of MB for up to `parse_timeout_seconds`.
- Column verification needs a text header naming the columns, and a row whose numbers match the header. Headers, row labels and month names are English (plus a few Turkish keywords); other layouts, wrapped rows and non-English documents go to review, not to acceptance.
- Reading order is assumed for lines sharing a SKU: an extraction that lists them in another order is sent to review.
- The date is checked for presence, label and format, not for being *the* document date (a labelled delivery date would pass as the invoice date). Description and currency are checked for presence, not for belonging to a particular row.
- Scanned PDFs are only flagged; there is no OCR.
- Cross-document checks (purchase order against invoice) are not part of this component.

### Extraction API

`ExtractionService` joins the `DocumentExtractor` and the `GuardrailEngine` and persists the run. Extraction needs Neo4j, `OPENAI_API_KEY` and `OPENAI_MODEL`; without them `POST .../extract` answers `503` and `GET .../extraction` still works.

| Endpoint | Description |
| --- | --- |
| `POST /documents/{id}/extract` | Starts the extraction (a paid model call) and returns at once with the record: `202` when a run started or is in progress, `200` when the document was already extracted (no new call). `?force=true` runs it again. `404` unknown document or missing file, `409` automatic retries used up, `429` too many extractions running (`Retry-After`), `503` not configured |
| `GET /documents/{id}/extraction` | The record, or `404` if there is none |
| `GET /capabilities` | `{"extraction": {"available": bool, "reason": null \| "database_not_configured" \| "model_not_configured"}}`. Only booleans and a reason code: never a key, model name or URI. |

**Flow.** Claim the run in Neo4j, read the PDF in a thread, run `precheck_pdf` (a PDF that fails it is `skipped` and the model is never called), call the model, run the guardrails in a thread (parsing is also isolated in a child process, see Guardrails), store the outcome. A client disconnect does not stop a run: it continues in a background task of the backend process (no queue, broker or extra service).

**Status and decision are separate.** `status` is the run: `processing`, `completed`, `failed` (no usable outcome, see `error`) or `skipped` (precheck refused). `decision` is the guardrail verdict (`accepted`, `requires_review`, `rejected`) and is set when the guardrails ran (including a precheck refusal). A run can be `completed` and `rejected`. Only `decision: accepted` is trustworthy; `claims` is the model's raw, unverified output.

**Stored** on one `(:UploadedFile)-[:HAS_EXTRACTION]->(:Extraction)` node per document: status, decision and reasons, model, response id, token usage, model latency, guardrail latency, total duration, `started_at`, `finished_at`, attempt, error kind and message, the claims, and the full guardrail report (or the precheck results). The label `:Trusted` is set only while the decision is `accepted` and removed when a new run starts, so graph code must match `(:Extraction:Trusted)` and can never read a review or rejected result. Deleting a document deletes its extraction node, and cancels a run in progress.

**Concurrency and failure handling.**
- A run is claimed in one write transaction that locks the node, so concurrent or duplicate `POST`s start exactly one run (the others get the record in progress). A unique constraint on `Extraction.file_id` covers the first-time race.
- At most `EXTRACTION_MAX_CONCURRENCY` runs at once; more are refused with `429`, not queued.
- A failed run, or a stale one, is retried by repeating the `POST`, up to `EXTRACTION_MAX_ATTEMPTS`; then `409` until `force=true`. A finished run is never redone without `force`.
- Every run holds a lease (`OPENAI_TOTAL_TIMEOUT_SECONDS` plus 120 s). `processing` past its lease is `stale: true` (the process died or restarted); the next `POST` takes it over. A run only stores its result if it still owns the record (compare-and-set on a run id), so a slow, superseded run cannot overwrite its successor.
- Model timeouts and errors, a missing file, a guardrail crash (the paid claims are kept, nothing is trusted), shutdown or deletion (cancellation) all end in `failed` with a safe error kind.
- Storing the result is attempted twice. If the database stays unavailable the result is lost and the record stays `processing` until the lease ends, then a retry recovers it (and pays again).

- **Database outage:** the Neo4j driver's transaction retry time is bounded by `NEO4J_TIMEOUT_SECONDS` (it was 30 s by default), so every endpoint that needs the database answers `503` within a few seconds when Neo4j is unreachable.
- **Shutdown:** stopping the backend cancels running extractions and records them as `failed` (`cancelled`) before the database connection closes; the threads they were waiting on are not killed, but each is bounded by the parse deadline.
- **Logs** carry ids, status, error kinds and exception types only. Claims, guardrail reports and exception messages or tracebacks (which can quote document content) are never logged; a test checks this with a canary value.

**Limitations.** One backend process is assumed for the concurrency limit and cancellation (the claim itself is safe across processes). A run interrupted by a restart is not detected until its lease ends or someone repeats the `POST`. Results of a document's earlier attempts are overwritten, not kept as history. No authentication, as for the rest of the API. Tests use a mocked OpenAI client; no API call has been made.

### Document model

`document_intelligence.documents` defines the Pydantic models for `PurchaseOrder`, `DeliveryNote` and `Invoice` (a discriminated union on `document_type`, exposed as `Document`). Shared fields: `document_id`, `document_number`, `date`, `supplier`, optional `currency`, `total_amount`, `tax_amount`, `discount_amount`, optional `purchase_order_reference` (must be absent on a purchase order) and `line_items`. Each line has optional `sku`, `description`, `quantity`, `unit_price`, `currency` (ISO 4217 code) and `line_total`; `Evidence` (`document_id`, `page_number`, `source_text`) can be attached to documents and lines, and must point at the owning document.

Required line fields: purchase order `quantity`, `unit_price`, `currency`; delivery note `quantity`; invoice also `line_total`. Amounts are `Decimal` (floats are rejected) and serialize to JSON as strings.

Missing values are `None` and never guessed; a missing required or an invalid value raises `ValidationError`. Values that are valid but contradict each other (`line_total` != `quantity` * `unit_price`, or `total_amount` != line totals + `tax_amount` - `discount_amount`) are kept and reported by `consistency_issues()`. The document total is checked only when both tax and discount are given (either may otherwise be included in it) and the document and line currencies agree; a document/line currency conflict is itself reported.

### Synthetic sample dataset

`data/samples/` holds 8 scenarios of 3 PDFs each (24 PDFs): `purchase_order.pdf`, `delivery_note.pdf` and `invoice.pdf`, plus a `ground_truth.json` per scenario. All companies, products and amounts are invented, and every page is marked as a synthetic sample.

| Scenario | Planted finding |
| --- | --- |
| `01_normal_match` | none |
| `02_over_invoicing` | invoice quantity exceeds the delivered quantity |
| `03_under_delivery` | delivered quantity is below the ordered quantity |
| `04_over_delivery` | delivered quantity is above the ordered quantity |
| `05_price_mismatch` | invoice unit price differs from the purchase order |
| `06_line_total_error` | an invoice line total is not quantity x unit price |
| `07_missing_po_reference` | the invoice has no purchase order reference |
| `08_missing_sku` | an invoice line has no SKU |

`ground_truth.json` contains the three documents (validated with the domain models above) and `expected_findings` (`code`, `document_type`, 0-based `line_index`, `detail`). The generator is `backend/scripts/generate_samples.py`; it uses a fixed seed, so output is reproducible, and ReportLab and pypdf are dev dependencies. Regenerate from `backend/`:

```powershell
uv run python scripts/generate_samples.py
```

Tests check that the ground truth validates, that the text extracted from each PDF matches it, and that the committed files equal a fresh generation.

### Neo4j

Neo4j Community `2026.11.0` (pinned) runs through Docker Compose, with ports bound to `127.0.0.1`. Set `NEO4J_PASSWORD` in `.env` first; Compose refuses to start without it. Graph data lives in the `neo4j_data` Docker volume; uploaded PDFs live in the `uploads_data` volume mounted at `/data/uploads` in the backend. Both survive `docker compose down`; `docker compose down -v` deletes them.

```powershell
docker compose up -d --wait   # start Neo4j; browser UI at http://localhost:7474
docker compose stop           # stop, keeping data
docker compose down           # remove the container, keeping the volume and its data
```

**Changing the password.** `NEO4J_PASSWORD` sets the initial password only when Neo4j starts with an empty data volume. Editing `.env` afterwards does not change the password stored in the database, and the backend will then fail to authenticate. There are two options:

- Change it in place and keep the data: run `ALTER CURRENT USER SET PASSWORD FROM '<old>' TO '<new>'` in `cypher-shell`, then update `.env`.
- Reset by recreating the volume: `docker compose down -v`. **This permanently deletes all data in the Neo4j volume.** Only use it when the data can be lost or has been backed up.

### Tests

`pytest` treats every warning as an error, including `ResourceWarning` (unclosed drivers or sockets). `httpx2` (not `httpx`) is the dev dependency because Starlette's `TestClient` prefers it and deprecates `httpx`; both Starlette's `full` extra and FastAPI's `standard` extra require `httpx2>=2.0.0`.

Unit tests are isolated from the shell environment and the local `.env`, and use no external services. Integration tests (`-m integration`) run against a real Neo4j started with Compose and read the root `.env`; they are skipped when no password is configured. The default `pytest` run excludes them.

## Frontend

React + TypeScript (strict) + Vite, Tailwind CSS, React Router, Vitest + React Testing Library, ESLint. Requires Node.js `^22.22.2`, `^24.15.0` or `>=26` (the strictest dependency ranges, from Vitest and jsdom; Vite alone needs `^20.19.0 || >=22.12.0`). Only Node 26.13.1 has been tested. Run from `frontend/`:

```powershell
npm ci               # clean install from package-lock.json
npm run dev          # http://localhost:5173 (start the backend too)
npm run lint
npm run typecheck
npm test
npm run build
```

In development, Vite proxies `/api/*` to the backend (`http://127.0.0.1:$BACKEND_PORT`, default 8000) and strips the `/api` prefix, so no CORS setup is needed. The header shows the backend status from `GET /health`, with loading, timeout (5 s), connection-error and invalid-response states.

### Pages

Every page shows only data the backend returns. The document list and the run summaries come from one `GET /documents` request (refreshed every 4 s, at most 150 times, while a run is in progress). The full record (`GET /documents/{id}/extraction`) is fetched only where it is needed and only for the documents whose summary reports it: Findings for documents with findings, Explore for `accepted` ones, Guardrails for those with a decision. `GET /capabilities` disables the extraction buttons when no model is configured.

| Route | Content |
| --- | --- |
| `/` Home | Upload, counts computed from the stored documents, and documents that need attention |
| `/documents` | Search, filter by run status and by guardrail decision, upload, delete, open the PDF |
| `/documents/:id` | PDF beside the extraction: start or retry a run (polling every 2 s while it runs), the guardrail decision in plain language, verified or candidate values with quoted evidence, and collapsible technical details (model, token usage, latency, policy reasons, every check) |
| `/findings` | Three separate sections: guardrail warnings (decide trust), financial inconsistencies (the PDF contradicts itself; never change the decision) and failed runs |
| `/explore` | Verified documents and line items only (decision `accepted`) |
| `/assistant` | Not connected: the backend has no question-answering endpoint |
| `/developer/guardrails` | Per-check pass/fail counts and policy reasons |
| `/developer/evaluation` | Tokens and latency of stored runs; accuracy against ground truth is not measured |

The run status (`processing`, `completed`, `failed`, `skipped`) and the guardrail decision (`accepted`, `requires_review`, `rejected`) are always displayed separately. The UI has no approval action: `requires_review` data is labelled unverified and is never presented as trusted.

Node is pinned to 26.13.1 in `frontend/.nvmrc` (used by CI) and in `frontend/Dockerfile`. TypeScript is pinned to 6.0.x because `typescript-eslint` does not yet support TypeScript 7.

## Continuous Integration

`.github/workflows/ci.yml` runs on pushes to `main` and on pull requests:

- **backend**: `uv sync --locked`, Ruff lint and format check, unit tests with coverage, and integration tests against a Neo4j service container. Python is pinned by `backend/.python-version` (3.13.18) and uv to 0.13.10.
- **frontend**: `npm ci`, lint, typecheck, tests and build on the Node version in `frontend/.nvmrc`.
- **docker**: `docker compose up --build --wait`, then checks `/api/health` and `/api/ready` through the frontend proxy. This job and the Neo4j service use a throwaway CI-only password. Third-party actions are pinned to commit SHAs (the version is in a trailing comment), the workflow has read-only `contents` permission, checkouts do not persist credentials, and each job has a 15-minute timeout. uv and npm dependencies are cached.
