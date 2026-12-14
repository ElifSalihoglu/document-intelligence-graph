import { failure, send, unexpectedResponse } from './http'

export type RunStatus = 'processing' | 'completed' | 'failed' | 'skipped'
export type Decision = 'accepted' | 'requires_review' | 'rejected'
export type CheckStatus = 'passed' | 'failed' | 'skipped'
export type Severity = 'info' | 'warning' | 'critical'
export type CheckCategory = 'extraction' | 'limits' | 'pdf' | 'evidence' | 'security' | 'financial'

export type GuardrailCheck = {
  check_id: string
  category: CheckCategory
  status: CheckStatus
  severity: Severity
  field: string | null
  code: string | null
  message: string
  latency_ms: number
}

export type Evidence = { page_number: number; source_text: string }
export type Amount = string | number | null

export type ExtractedLine = {
  sku: string | null
  description: string | null
  quantity: Amount
  unit_price: Amount
  currency: string | null
  line_total: Amount
  evidence: Evidence[]
}

export type ExtractedDocument = {
  document_type: 'purchase_order' | 'delivery_note' | 'invoice'
  document_number: string
  date: string
  supplier: string
  currency: string | null
  total_amount: Amount
  tax_amount: Amount
  discount_amount: Amount
  purchase_order_reference: string | null
  line_items: ExtractedLine[]
  evidence: Evidence[]
}

export type GuardrailReport = {
  policy: {
    decision: Decision
    reasons: string[]
    extraction_failures: GuardrailCheck[]
    financial_findings: GuardrailCheck[]
  }
  results: GuardrailCheck[]
  /** Graph data: set only when the decision is "accepted". */
  verified_document: ExtractedDocument | null
  /** For a human to compare with the PDF: set only when the decision is "requires_review". */
  review_candidate: ExtractedDocument | null
  total_latency_ms: number
}

/**
 * The extraction run (`status`) and the guardrail verdict (`decision`) are separate things:
 * a run can be "completed" and still be "rejected". The model's raw `claims` are deliberately
 * not typed here: they are unverified and the UI never shows them.
 */
export type ExtractionRecord = {
  document_id: string
  status: RunStatus
  attempt: number
  started_at: string
  finished_at: string | null
  stale: boolean
  decision: Decision | null
  decision_reasons: string[]
  model: string | null
  response_id: string | null
  usage: { input_tokens: number; output_tokens: number; total_tokens: number } | null
  extraction_latency_seconds: number | null
  guardrail_latency_ms: number | null
  duration_seconds: number | null
  error: { kind: string; message: string } | null
  precheck: GuardrailCheck[] | null
  guardrails: GuardrailReport | null
}

/**
 * The light view of a run that `GET /documents` carries. The counts mirror the two lists of
 * the guardrail policy, so the UI knows which documents have details worth fetching.
 */
export type ExtractionSummary = Pick<
  ExtractionRecord,
  | 'status'
  | 'decision'
  | 'attempt'
  | 'stale'
  | 'started_at'
  | 'finished_at'
  | 'model'
  | 'usage'
  | 'extraction_latency_seconds'
  | 'guardrail_latency_ms'
  | 'duration_seconds'
  | 'error'
> & {
  extraction_failure_count: number
  financial_finding_count: number
  issue_message: string | null
}

export const RUN_STATUSES: readonly string[] = ['processing', 'completed', 'failed', 'skipped']

const isRecord = (value: unknown): value is ExtractionRecord => {
  const v = value as Record<string, unknown> | null
  return (
    typeof v === 'object' &&
    v !== null &&
    typeof v.document_id === 'string' &&
    typeof v.status === 'string' &&
    RUN_STATUSES.includes(v.status) &&
    typeof v.attempt === 'number'
  )
}

/** The run of one document, or null when none was ever started. */
export async function getExtraction(id: string, signal?: AbortSignal): Promise<ExtractionRecord | null> {
  const response = await send(`/documents/${encodeURIComponent(id)}/extraction`, { signal })
  if (response.status === 404) return null
  if (!response.ok) throw await failure(response)
  const body: unknown = await response.json().catch(() => null)
  if (!isRecord(body)) throw unexpectedResponse()
  return body
}

/**
 * Starts a run (a paid model call) or joins/returns the existing one. Without `force` the
 * backend retries a failed run a bounded number of times, then answers 409.
 */
export async function startExtraction(id: string, force = false): Promise<ExtractionRecord> {
  const query = force ? '?force=true' : ''
  const response = await send(`/documents/${encodeURIComponent(id)}/extract${query}`, { method: 'POST' })
  if (!response.ok) throw await failure(response)
  const body: unknown = await response.json().catch(() => null)
  if (!isRecord(body)) throw unexpectedResponse()
  return body
}
