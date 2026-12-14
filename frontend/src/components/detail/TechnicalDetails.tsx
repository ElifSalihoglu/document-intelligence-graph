import type { ReactNode } from 'react'
import type { ExtractionRecord } from '../../api/extractions'
import { formatCount, formatDateTime, formatMs, formatSeconds } from '../../lib/format'
import { CATEGORY_LABELS, checksOf, DECISION_LABELS } from '../../lib/outcome'

const Row = ({ label, children }: { label: string; children: ReactNode }) => (
  <div className="contents">
    <dt className="text-muted">{label}</dt>
    <dd className="break-all">{children}</dd>
  </div>
)

/** Everything an engineer wants to see, collapsed by default. */
export function TechnicalDetails({ record }: { record: ExtractionRecord }) {
  const checks = checksOf(record)
  return (
    <details className="py-6">
      <summary className="font-serif text-lg">Technical details</summary>
      <dl className="mt-3 grid grid-cols-[auto_1fr] gap-x-6 gap-y-1.5 text-sm">
        <Row label="Model">{record.model ?? '—'}</Row>
        <Row label="Response ID">
          <span className="font-mono text-xs">{record.response_id ?? '—'}</span>
        </Row>
        <Row label="Run status">{record.status}</Row>
        <Row label="Attempt">{record.attempt}</Row>
        <Row label="Started">{formatDateTime(record.started_at)}</Row>
        <Row label="Finished">{record.finished_at ? formatDateTime(record.finished_at) : '—'}</Row>
        <Row label="Input tokens">{formatCount(record.usage?.input_tokens)}</Row>
        <Row label="Output tokens">{formatCount(record.usage?.output_tokens)}</Row>
        <Row label="Total tokens">{formatCount(record.usage?.total_tokens)}</Row>
        <Row label="Model latency">{formatSeconds(record.extraction_latency_seconds)}</Row>
        <Row label="Guardrail latency">{formatMs(record.guardrail_latency_ms)}</Row>
        <Row label="Run duration">{formatSeconds(record.duration_seconds)}</Row>
        <Row label="Policy decision">{record.decision ? DECISION_LABELS[record.decision] : '—'}</Row>
        <Row label="Decision reasons">
          {record.decision_reasons.length > 0 ? (
            <span className="font-mono text-xs">{record.decision_reasons.join(', ')}</span>
          ) : (
            '—'
          )}
        </Row>
        {record.error && (
          <Row label="Error">
            <span className="font-mono text-xs">{record.error.kind}</span> — {record.error.message}
          </Row>
        )}
      </dl>

      {checks.length > 0 && (
        <>
          <h3 className="mt-5 text-sm font-semibold">Guardrail checks ({checks.length})</h3>
          <div className="mt-2 overflow-x-auto border-y border-ink/60">
            <table className="w-full text-left text-xs">
              <thead className="border-b border-rule text-muted">
                <tr>
                  {['Check', 'Category', 'Status', 'Severity', 'Field', 'Code', 'Time'].map((h) => (
                    <th key={h} scope="col" className="py-1.5 pr-3 font-medium">
                      {h}
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {checks.map((c, index) => (
                  <tr key={`${c.check_id}-${index}`} className="border-b border-rule align-top last:border-0">
                    <td className="py-1.5 pr-3 font-mono">{c.check_id}</td>
                    <td className="py-1.5 pr-3">{CATEGORY_LABELS[c.category]}</td>
                    <td className="py-1.5 pr-3">{c.status}</td>
                    <td className="py-1.5 pr-3">{c.severity}</td>
                    <td className="py-1.5 pr-3 font-mono">{c.field ?? '—'}</td>
                    <td className="py-1.5 pr-3 font-mono">{c.code ?? '—'}</td>
                    <td className="py-1.5 pr-3">{formatMs(c.latency_ms)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </>
      )}
    </details>
  )
}
