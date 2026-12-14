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
| `STORAGE_DIR` | backend | Directory for uploaded PDFs (default `data/uploads` in the repository; `/data/uploads`, a Docker volume, in Compose) |
| `MAX_UPLOAD_BYTES` | backend | Maximum PDF size in bytes (default 20 MiB) |
| `BACKEND_PORT` | Vite dev server, Compose | Backend port: the Vite proxy target and the published Compose port (default 8000) |
| `FRONTEND_PORT` | Compose | Published frontend port (default 8080) |
| `VITE_API_BASE_URL` | frontend | API base path or URL (default `/api`) |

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
| `GET /documents` | Metadata of all uploads, newest first. |
| `GET /documents/{id}/file` | The PDF, served inline. `404` for an unknown id. |
| `DELETE /documents/{id}` | Removes the metadata and the file. `204`, or `404` for an unknown id. |

Details:
- The client filename is kept only as a display label (directories and control characters removed). Files are named by a server-generated UUID and ids in URLs must be UUIDs, so no client input reaches a filesystem path.
- Duplicates are detected by SHA-256 of the content, whatever the filename. A unique constraint on `sha256` makes concurrent identical uploads store exactly one file; the others get `409`.
- The file is streamed to a temporary `.part` file, validated, then moved into place. Any failure, including a database error, removes the file. Leftover `.part` files are deleted at startup.
- Validation: `%PDF-` header, `%%EOF` near the end, parsable with `pypdf`, not encrypted, at least one page. Nothing is extracted from the content.
- nginx accepts request bodies up to 21 MB on `/api/`; the backend enforces the exact limit.

The Documents page uploads, lists, opens (in a new tab) and deletes PDFs, with loading, error and empty states.

### Document extraction

`document_extractor.DocumentExtractor` sends a PDF to a multimodal OpenAI model with the official SDK (Responses API, PDF as an `input_file`, Structured Outputs, `store=False`). It is a library component: no endpoint calls it yet and nothing is persisted. `create_extractor(settings)` returns `None` unless both `OPENAI_API_KEY` and `OPENAI_MODEL` are set.

- **Schemas** (`extraction_schemas.py`) are separate from the domain models: every field is required but nullable, amounts and dates are text, and the result is one of `ExtractedPurchaseOrder`, `ExtractedDeliveryNote`, `ExtractedInvoice` or `UnknownDocument` (returned instead of forcing a type).
- **Missing values** are `null`; the model is told never to guess, infer or calculate.
- **Evidence** (`page_number`, `source_text`) is kept as `ClaimedEvidence`: the model's unverified claim, not checked against the PDF. The critical amounts (document `total_amount`, `tax_amount`, `discount_amount`; line `quantity`, `unit_price`, `line_total`) are `ClaimedValue`s: a `value` with the evidence of that very value (a value without evidence is an unsupported claim). Other fields use the evidence lists of the document and of the line.
- **Document ID** is passed in by the backend; the schema has no such field and rejects extra ones.
- **Untrusted PDF**: the instructions say the PDF is data, not instructions, the model has no tools, and it can only answer in the fixed schema.
- **Retries and deadline**: the SDK client is configured explicitly (`OPENAI_MAX_RETRIES`, `OPENAI_TIMEOUT_SECONDS`) and `OPENAI_TOTAL_TIMEOUT_SECONDS` bounds the whole extraction; exceeding it is a `timeout` error.
- **Errors** raise `ExtractionError` with a `kind` (`timeout`, `api_error`, `refusal`, `incomplete`, `invalid_output`) and a message without document content or provider details.
- **Logging**: document id, model, status, latency and token usage (also returned in `ExtractionOutcome`). Document content, model output and validation error details are never logged.

Tests use a mocked client; no API call is made.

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

Node is pinned to 26.13.1 in `frontend/.nvmrc` (used by CI) and in `frontend/Dockerfile`. TypeScript is pinned to 6.0.x because `typescript-eslint` does not yet support TypeScript 7.

## Continuous Integration

`.github/workflows/ci.yml` runs on pushes to `main` and on pull requests:

- **backend**: `uv sync --locked`, Ruff lint and format check, unit tests with coverage, and integration tests against a Neo4j service container. Python is pinned by `backend/.python-version` (3.13.18) and uv to 0.13.10.
- **frontend**: `npm ci`, lint, typecheck, tests and build on the Node version in `frontend/.nvmrc`.
- **docker**: `docker compose up --build --wait`, then checks `/api/health` and `/api/ready` through the frontend proxy. This job and the Neo4j service use a throwaway CI-only password. Third-party actions are pinned to commit SHAs (the version is in a trailing comment), the workflow has read-only `contents` permission, checkouts do not persist credentials, and each job has a 15-minute timeout. uv and npm dependencies are cached.
