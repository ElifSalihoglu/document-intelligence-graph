import type { Decision, ExtractionRecord, GuardrailCheck, RunStatus, Severity } from '../api/extractions'

export type Tone = 'neutral' | 'forest' | 'clay' | 'cobalt' | 'mustard'

/** Run status as shown to the user. "none" is a document without any run. */
export type RunView = RunStatus | 'none' | 'interrupted'

/** Anything that carries a run status and a guardrail decision: a summary or a full record. */
type Outcome = Pick<ExtractionRecord, 'status' | 'stale' | 'decision'>

export function runView(extraction: Outcome | null): RunView {
  if (!extraction) return 'none'
  return extraction.status === 'processing' && extraction.stale ? 'interrupted' : extraction.status
}

/** The guardrail verdict, or null when there is none (no run, still running, run failed). */
export const decisionOf = (extraction: Outcome | null): Decision | null => extraction?.decision ?? null

export const RUN_LABELS: Record<RunView, string> = {
  none: 'Not started',
  processing: 'Extracting',
  interrupted: 'Interrupted',
  completed: 'Finished',
  failed: 'Failed',
  skipped: 'Skipped',
}

export const RUN_TONES: Record<RunView, Tone> = {
  none: 'neutral',
  processing: 'cobalt',
  interrupted: 'mustard',
  completed: 'neutral',
  failed: 'clay',
  skipped: 'neutral',
}

export const DECISION_LABELS: Record<Decision, string> = {
  accepted: 'Verified',
  requires_review: 'Needs review',
  rejected: 'Rejected',
}

export const DECISION_TONES: Record<Decision, Tone> = {
  accepted: 'forest',
  requires_review: 'mustard',
  rejected: 'clay',
}

export const DECISION_SUMMARIES: Record<Decision, string> = {
  accepted: 'Every value was found in the PDF and passed the checks, so this data can be relied on.',
  requires_review:
    'Some values could not be verified automatically. Compare them with the PDF before relying on them.',
  rejected:
    'The extraction contradicted the PDF or broke a safety limit, so none of it is used.',
}

export const CATEGORY_LABELS: Record<GuardrailCheck['category'], string> = {
  extraction: 'Document type',
  limits: 'Size limits',
  pdf: 'PDF readability',
  evidence: 'Evidence in the PDF',
  security: 'Security',
  financial: 'Document arithmetic',
}

export const SEVERITY_LABELS: Record<Severity, string> = {
  info: 'Info',
  warning: 'Warning',
  critical: 'Critical',
}

/** `line_items[1].quantity` -> "Line 2 · quantity". */
export function humanizeField(field: string | null): string | null {
  if (!field) return null
  const match = /^line_items\[(\d+)\]\.?(.*)$/.exec(field)
  if (match) {
    const rest = (match[2] ?? '').replace(/_/g, ' ')
    return `Line ${Number(match[1]) + 1}${rest ? ` · ${rest}` : ''}`
  }
  return field.replace(/_/g, ' ')
}

export const ERROR_KIND_LABELS: Record<string, string> = {
  timeout: 'The model did not answer in time.',
  api_error: 'The model service returned an error.',
  refusal: 'The model declined to read this document.',
  incomplete: 'The answer was cut off.',
  invalid_output: 'The answer did not have the expected structure.',
  busy: 'The server was too busy to start the run.',
  cancelled: 'The run was cancelled.',
}

/** Every guardrail check of a run: the full report, or only the PDF pre-check when skipped. */
export const checksOf = (record: ExtractionRecord): GuardrailCheck[] =>
  record.guardrails?.results ?? record.precheck ?? []
