import type { ExtractionRecord, GuardrailCheck } from '../../api/extractions'
import { CATEGORY_LABELS, checksOf, DECISION_SUMMARIES, humanizeField, SEVERITY_LABELS } from '../../lib/outcome'
import { Badge, DecisionBadge } from '../Badge'

function CheckList({ checks }: { checks: GuardrailCheck[] }) {
  return (
    <ul className="mt-2 divide-y divide-rule border-y border-rule">
      {checks.map((check, index) => (
        <li key={`${check.check_id}-${check.field ?? ''}-${index}`} className="py-2.5 text-sm">
          <div className="flex flex-wrap items-center gap-2">
            <Badge tone={check.severity === 'critical' ? 'clay' : 'mustard'}>{SEVERITY_LABELS[check.severity]}</Badge>
            <span className="text-xs text-muted">
              {CATEGORY_LABELS[check.category]}
              {humanizeField(check.field) ? ` · ${humanizeField(check.field)}` : ''}
            </span>
          </div>
          <p className="mt-1 text-ink">{check.message}</p>
        </li>
      ))}
    </ul>
  )
}

/** The guardrail verdict on what was extracted, in plain language. Technical detail lives elsewhere. */
export function GuardrailPanel({ record }: { record: ExtractionRecord | null }) {
  const decision = record?.decision ?? null
  let body

  if (!record || !decision) {
    const reason = !record
      ? 'The guardrails run after an extraction finishes.'
      : record.status === 'processing'
        ? 'The guardrails run when the extraction finishes.'
        : 'The run failed before anything could be checked, so there is no decision.'
    body = <p className="text-sm text-muted">No decision yet. {reason}</p>
  } else {
    const checks = checksOf(record)
    const passed = checks.filter((c) => c.status === 'passed').length
    const failedChecks = checks.filter((c) => c.status === 'failed').length
    const failures =
      record.guardrails?.policy.extraction_failures ?? (record.precheck ?? []).filter((c) => c.status === 'failed')
    const financial = record.guardrails?.policy.financial_findings ?? []
    body = (
      <>
        <p className="text-sm text-ink">{DECISION_SUMMARIES[decision]}</p>
        <p className="mt-1 text-xs text-muted">
          {passed} of {checks.length} checks passed{failedChecks > 0 ? `, ${failedChecks} failed` : ''}.
        </p>
        {failures.length > 0 && (
          <div className="mt-4">
            <h3 className="text-sm font-semibold">Why not fully trusted</h3>
            <CheckList checks={failures} />
          </div>
        )}
        {financial.length > 0 && (
          <div className="mt-4">
            <h3 className="text-sm font-semibold">The document contradicts itself</h3>
            <p className="mt-1 text-xs text-muted">
              These numbers were read correctly but do not add up. They are findings about the PDF and do not change
              the decision.
            </p>
            <CheckList checks={financial} />
          </div>
        )}
      </>
    )
  }

  return (
    <section aria-labelledby="guardrail-heading" className="border-b border-rule py-6">
      <div className="flex items-center justify-between gap-3">
        <h2 id="guardrail-heading" className="font-serif text-lg">
          Guardrail decision
        </h2>
        {decision && <DecisionBadge decision={decision} />}
      </div>
      <div className="mt-2">{body}</div>
    </section>
  )
}
