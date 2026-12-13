# Document Intelligence Graph

Analyzes purchase orders, delivery notes and invoices with multimodal AI, builds a knowledge graph of the extracted entities, detects cross-document discrepancies, and answers questions with evidence tied back to the source documents.

> Status: backend skeleton with `GET /health`. Extraction, graph and UI are not implemented yet (see [Roadmap](#roadmap)).

## MVP Scope

1. **Extraction** — a multimodal OpenAI model reads uploaded document images/PDFs and returns structured, schema-validated fields (parties, line items, quantities, prices, dates, references).
2. **Graph construction** — extracted entities and their relations (e.g. PO → delivery note → invoice, shared line items) are stored in Neo4j.
3. **Discrepancy detection** — deterministic rules over the graph flag mismatches such as quantity, unit price, total, or missing counterpart document.
4. **Evidence-grounded Q&A** — natural-language questions are answered from graph queries, with citations to the source document and field.
5. **Web UI** — upload documents, browse the graph, review discrepancies and ask questions.

Out of scope for the MVP: custom OCR, ML-based anomaly detection, additional RAG frameworks, relational databases beyond Neo4j.

## Technology Stack

| Layer | Technology |
| --- | --- |
| Backend | Python 3.13, uv, FastAPI, Pydantic |
| AI | OpenAI API (multimodal extraction and answer generation) |
| Graph store | Neo4j |
| Frontend | React, TypeScript, Vite |
| Infrastructure | Docker Compose |
| Quality | Pytest, Ruff, Vitest, ESLint |
| CI | GitHub Actions |

## Roadmap

- [x] **1.1** Repository initialization
- [x] **1.2** Backend skeleton (FastAPI, uv project, Ruff, Pytest)
- [ ] **1.3** Frontend skeleton (Vite, React, TypeScript, ESLint, Vitest)
- [ ] **1.4** Docker Compose (backend, frontend, Neo4j) and CI workflow
- [ ] **2** Document schemas and multimodal extraction
- [ ] **3** Neo4j graph model and ingestion
- [ ] **4** Cross-document discrepancy detection
- [ ] **5** Evidence-grounded question answering
- [ ] **6** UI for upload, graph exploration and discrepancy review

## Configuration

Copy `.env.example` to `.env` at the repository root and fill in the values. `.env` is git-ignored. The backend always reads that file, regardless of the directory it is launched from; real environment variables take precedence.

```powershell
Copy-Item .env.example .env
```

## Backend

Requires [uv](https://docs.astral.sh/uv/) (Python 3.13 is provisioned automatically). Run from `backend/`:

```powershell
uv sync --locked                                                   # install dependencies
uv run uvicorn --factory document_intelligence.main:create_app --reload   # http://127.0.0.1:8000/health
uv run pytest -q                                                   # tests
uv run pytest --cov=document_intelligence --cov-report=term-missing  # tests with coverage
uv run ruff check .                                                # lint
uv run ruff format --check .                                       # formatting
```
