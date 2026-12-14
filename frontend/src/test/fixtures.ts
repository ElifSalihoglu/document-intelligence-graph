import { vi } from 'vitest'
import type { DocumentSummary } from '../api/documents'
import type {
  ExtractedDocument,
  ExtractionRecord,
  ExtractionSummary,
  GuardrailCheck,
  GuardrailReport,
} from '../api/extractions'

export const docId = (n: number) => `00000000-0000-4000-8000-00000000000${n}`

export const doc = (n: number, overrides: Partial<DocumentSummary> = {}): DocumentSummary => ({
  id: docId(n),
  filename: `file${n}.pdf`,
  size_bytes: 2048,
  page_count: 1,
  sha256: 'a'.repeat(64),
  uploaded_at: '2026-01-05T10:00:00.000000Z',
  extraction: null,
  ...overrides,
})

export const check = (overrides: Partial<GuardrailCheck> = {}): GuardrailCheck => ({
  check_id: 'pdf.readable',
  category: 'pdf',
  status: 'passed',
  severity: 'info',
  field: null,
  code: null,
  message: 'PDF is readable.',
  latency_ms: 2,
  ...overrides,
})

export const failedCheck = (overrides: Partial<GuardrailCheck> = {}) =>
  check({
    check_id: 'grounding.identifier',
    category: 'evidence',
    status: 'failed',
    severity: 'warning',
    code: 'quote_not_found',
    message: 'The quoted text was not found on the page.',
    ...overrides,
  })

export const extracted = (overrides: Partial<ExtractedDocument> = {}): ExtractedDocument => ({
  document_type: 'invoice',
  document_number: 'INV-1',
  date: '2026-01-02',
  supplier: 'Acme GmbH',
  currency: 'EUR',
  total_amount: '120.00',
  tax_amount: null,
  discount_amount: null,
  purchase_order_reference: 'PO-9',
  line_items: [
    {
      sku: 'W-1',
      description: 'Widget',
      quantity: '2',
      unit_price: '60.00',
      currency: 'EUR',
      line_total: '120.00',
      evidence: [{ page_number: 2, source_text: 'W-1 Widget 2 60.00' }],
    },
  ],
  evidence: [{ page_number: 1, source_text: 'Invoice INV-1' }],
  ...overrides,
})

export const record = (n: number, overrides: Partial<ExtractionRecord> = {}): ExtractionRecord => ({
  document_id: docId(n),
  status: 'completed',
  attempt: 1,
  started_at: '2026-01-05T10:01:00Z',
  finished_at: '2026-01-05T10:01:10Z',
  stale: false,
  decision: null,
  decision_reasons: [],
  model: 'test-model',
  response_id: 'resp_1',
  usage: { input_tokens: 1000, output_tokens: 200, total_tokens: 1200 },
  extraction_latency_seconds: 4.5,
  guardrail_latency_ms: 30,
  duration_seconds: 6,
  error: null,
  precheck: null,
  guardrails: null,
  ...overrides,
})

const report = (decision: GuardrailReport['policy']['decision'], o: Partial<GuardrailReport> = {}): GuardrailReport => ({
  policy: { decision, reasons: [], extraction_failures: [], financial_findings: [] },
  results: [check()],
  verified_document: null,
  review_candidate: null,
  total_latency_ms: 30,
  ...o,
})

export const accepted = (n: number, document = extracted()) =>
  record(n, { decision: 'accepted', guardrails: report('accepted', { verified_document: document }) })

export const needsReview = (n: number, document = extracted({ document_number: 'CAND-1' })) => {
  const failure = failedCheck({ field: 'document_number' })
  const financial = check({
    check_id: 'financial.consistency',
    category: 'financial',
    status: 'failed',
    severity: 'warning',
    code: 'total_mismatch',
    field: 'total_amount',
    message: 'The total does not match the lines.',
  })
  return record(n, {
    decision: 'requires_review',
    decision_reasons: ['grounding.identifier:quote_not_found'],
    guardrails: {
      ...report('requires_review', { review_candidate: document, results: [check(), failure, financial] }),
      policy: {
        decision: 'requires_review',
        reasons: ['grounding.identifier:quote_not_found'],
        extraction_failures: [failure],
        financial_findings: [financial],
      },
    },
  })
}

export const rejected = (n: number) => {
  const failure = failedCheck({
    check_id: 'security.prompt_injection',
    category: 'security',
    severity: 'critical',
    code: 'detected',
    message: 'The document tries to instruct the model.',
  })
  return record(n, {
    decision: 'rejected',
    decision_reasons: ['security.prompt_injection:detected'],
    guardrails: {
      ...report('rejected', { results: [failure] }),
      policy: {
        decision: 'rejected',
        reasons: ['security.prompt_injection:detected'],
        extraction_failures: [failure],
        financial_findings: [],
      },
    },
  })
}

export const failedRun = (n: number) =>
  record(n, {
    status: 'failed',
    attempt: 2,
    model: null,
    usage: null,
    error: { kind: 'timeout', message: 'The model call exceeded the time limit.' },
  })

/** What `GET /documents` would say about a record: the light view, derived like the backend does. */
export function summaryOf(record: ExtractionRecord): ExtractionSummary {
  const failedPrecheck = (record.precheck ?? []).filter((c) => c.status === 'failed')
  const failures = record.guardrails?.policy.extraction_failures ?? failedPrecheck
  const financial = record.guardrails?.policy.financial_findings ?? []
  return {
    status: record.status,
    decision: record.decision,
    attempt: record.attempt,
    stale: record.stale,
    started_at: record.started_at,
    finished_at: record.finished_at,
    model: record.model,
    usage: record.usage,
    extraction_latency_seconds: record.extraction_latency_seconds,
    guardrail_latency_ms: record.guardrail_latency_ms,
    duration_seconds: record.duration_seconds,
    error: record.error,
    extraction_failure_count: failures.length,
    financial_finding_count: financial.length,
    issue_message: (failures[0] ?? financial[0])?.message ?? null,
  }
}

export const json = (body: unknown, status = 200) =>
  new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } })

/**
 * A fake backend. A document whose number has a record in `extractions` carries that run's
 * summary, and the record answers GET /documents/:id/extraction (a missing one is a 404).
 * `onPost` answers POST /documents/:id/extract.
 */
export function mockBackend(options: {
  documents: DocumentSummary[]
  extractions?: Record<number, ExtractionRecord>
  capabilities?: { available: boolean; reason: string | null }
  onPost?: (url: string) => Response | Promise<Response>
}) {
  const numberOf = (id: string) => Number(id.slice(-1))
  const documents = options.documents.map((d) => {
    const record = options.extractions?.[numberOf(d.id)]
    return record ? { ...d, extraction: summaryOf(record) } : d
  })
  const fn = vi.fn(async (url: string, init?: RequestInit) => {
    if (url === '/api/health') return json({ status: 'ok' })
    if (url === '/api/capabilities') {
      return json({ extraction: options.capabilities ?? { available: true, reason: null } })
    }
    if (url === '/api/documents' && init?.method === 'POST') return json(documents[0], 201)
    if (url === '/api/documents') return json(documents)
    if (init?.method === 'POST') return (await options.onPost?.(url)) ?? json({ detail: 'unexpected' }, 500)
    const match = /\/documents\/(0{8}-0{4}-4000-8000-00000000000(\d))(\/extraction)?$/.exec(url)
    if (!match) return json({ detail: 'not found' }, 404)
    const document = documents.find((d) => d.id === match[1])
    if (!match[3]) return document ? json(document) : json({ detail: 'Document not found.' }, 404)
    const record = options.extractions?.[Number(match[2])]
    return record ? json(record) : json({ detail: 'No extraction for this document.' }, 404)
  })
  vi.stubGlobal('fetch', fn)
  return fn
}

/** The URLs (and methods) a mocked fetch was called with, to assert which requests were made. */
export const requested = (fetchMock: ReturnType<typeof mockBackend>) =>
  fetchMock.mock.calls.map(([url, init]) => `${init?.method ?? 'GET'} ${url}`)
