# Document Intelligence Graph

Analyzes purchase orders, delivery notes and invoices with multimodal AI, builds a knowledge graph of the extracted entities, detects cross-document discrepancies, and answers questions with evidence tied back to the source documents.

> Status: repository initialized. No application code yet (see [Roadmap](#roadmap)).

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
- [ ] **1.2** Backend skeleton (FastAPI, uv project, Ruff, Pytest)
- [ ] **1.3** Frontend skeleton (Vite, React, TypeScript, ESLint, Vitest)
- [ ] **1.4** Docker Compose (backend, frontend, Neo4j) and CI workflow
- [ ] **2** Document schemas and multimodal extraction
- [ ] **3** Neo4j graph model and ingestion
- [ ] **4** Cross-document discrepancy detection
- [ ] **5** Evidence-grounded question answering
- [ ] **6** UI for upload, graph exploration and discrepancy review

## Configuration

Copy `.env.example` to `.env` and fill in the values. `.env` is git-ignored.

```powershell
Copy-Item .env.example .env
```
