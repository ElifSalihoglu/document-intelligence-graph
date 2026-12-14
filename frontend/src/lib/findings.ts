import type { DocumentSummary } from '../api/documents'
import type { ExtractionRecord, GuardrailCheck } from '../api/extractions'

/**
 * A concrete problem worth a person's attention. The three kinds mean different things and
 * are shown apart:
 * - guardrail: a value could not be verified against the PDF; this decides whether the data is trusted.
 * - financial: the values were read correctly but the PDF's own numbers contradict each other;
 *   this never changes the guardrail decision.
 * - run: the extraction run itself failed or was interrupted, so nothing was checked.
 */
export type FindingKind = 'guardrail' | 'financial' | 'run'

export type Finding = {
  documentId: string
  filename: string
  kind: FindingKind
  severity: 'critical' | 'warning'
  field: string | null
  message: string
}

type Named = Pick<DocumentSummary, 'id' | 'filename'>

/** Run problems are known from the summary alone. */
export function runFinding(document: DocumentSummary): Finding | null {
  const run = document.extraction
  if (!run || !(run.status === 'failed' || (run.status === 'processing' && run.stale))) return null
  return {
    documentId: document.id,
    filename: document.filename,
    kind: 'run',
    severity: run.status === 'failed' ? 'critical' : 'warning',
    field: null,
    message: run.error?.message ?? 'The extraction run was interrupted.',
  }
}

/** Whether the summary says the full record holds guardrail or financial findings. */
export const hasCheckFindings = (document: DocumentSummary) =>
  (document.extraction?.extraction_failure_count ?? 0) + (document.extraction?.financial_finding_count ?? 0) > 0

/** Guardrail and financial findings of one full record (for a skipped run: its failed pre-checks). */
export function checkFindings(document: Named, record: ExtractionRecord): Finding[] {
  const failedPrecheck = (record.precheck ?? []).filter((c) => c.status === 'failed')
  const failures = record.guardrails?.policy.extraction_failures ?? failedPrecheck
  const financial = record.guardrails?.policy.financial_findings ?? []
  const toFinding = (check: GuardrailCheck, kind: 'guardrail' | 'financial'): Finding => ({
    documentId: document.id,
    filename: document.filename,
    kind,
    severity: kind === 'guardrail' && check.severity === 'critical' ? 'critical' : 'warning',
    field: check.field,
    message: check.message,
  })
  return [...failures.map((c) => toFinding(c, 'guardrail')), ...financial.map((c) => toFinding(c, 'financial'))]
}
