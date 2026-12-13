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
| Infrastructure | Docker Compose |
| Quality | Pytest, Ruff, Vitest, React Testing Library, ESLint |
| CI | GitHub Actions |

## Repository Layout

```
backend/     FastAPI application (src/document_intelligence) and tests
frontend/    React + TypeScript single-page app
data/samples/  committed synthetic sample documents (all other data/ content is git-ignored)
docker-compose.yml   Neo4j service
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
| `NEO4J_TIMEOUT_SECONDS` | backend | Connection timeout and per-request limit for `/ready` (0 to 60) |
| `BACKEND_PORT` | frontend dev server | Backend port the Vite proxy targets (default 8000) |
| `VITE_API_BASE_URL` | frontend | API base path or URL (default `/api`) |

Only `VITE_`-prefixed variables reach the browser bundle. Never put secrets in a `VITE_` variable. Settings are validated at startup, and `NEO4J_PASSWORD` is handled as a `SecretStr` that never appears in responses or logs.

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

### Neo4j

Neo4j Community `2026.11.0` (pinned) runs through Docker Compose, with ports bound to `127.0.0.1`. Set `NEO4J_PASSWORD` in `.env` first; Compose refuses to start without it. Graph data lives in the `neo4j_data` Docker volume.

```powershell
docker compose up -d --wait   # start Neo4j; browser UI at http://localhost:7474
docker compose stop           # stop, keeping data
docker compose down           # remove the container, keeping the volume and its data
```

**Changing the password.** `NEO4J_PASSWORD` sets the initial password only when Neo4j starts with an empty data volume. Editing `.env` afterwards does not change the password stored in the database, and the backend will then fail to authenticate. There are two options:

- Change it in place and keep the data: run `ALTER CURRENT USER SET PASSWORD FROM '<old>' TO '<new>'` in `cypher-shell`, then update `.env`.
- Reset by recreating the volume: `docker compose down -v`. **This permanently deletes all data in the Neo4j volume.** Only use it when the data can be lost or has been backed up.

### Tests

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

TypeScript is pinned to 6.0.x because `typescript-eslint` does not yet support TypeScript 7.
