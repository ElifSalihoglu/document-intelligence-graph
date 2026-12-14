import { Link } from 'react-router-dom'
import { useRecords } from '../api/useRecords'
import { useWorkspace } from '../api/useWorkspace'
import { DecisionBadge } from '../components/Badge'
import { EmptyState } from '../components/EmptyState'
import { Page, Section } from '../components/PageLayout'
import { WorkspaceGate } from '../components/WorkspaceGate'
import { formatMs } from '../lib/format'
import { CATEGORY_LABELS, checksOf } from '../lib/outcome'
import type { GuardrailCheck } from '../api/extractions'

type Tally = { check: GuardrailCheck; passed: number; failed: number; skipped: number; totalMs: number; runs: number }

export function GuardrailsPage() {
  const { workspace, reload } = useWorkspace()
  const documents = workspace.state === 'ready' ? workspace.documents : []
  const { records, loading, failed } = useRecords(documents.filter((d) => d.extraction?.decision).map((d) => d.id))

  return (
    <Page
      title="Guardrails"
      eyebrow="Developer Tools"
      lead="How each deterministic check has behaved across the stored extractions."
    >
      <WorkspaceGate workspace={workspace} reload={reload}>
        {(docs) => {
          const ready = docs.flatMap((document) => {
            const record = records.get(document.id)
            return record?.decision ? [{ document, record }] : []
          })
          if (ready.length === 0 && loading) {
            return <EmptyState title="Loading…" description="Fetching the guardrail results." />
          }
          if (ready.length === 0) {
            return (
              <EmptyState
                title="No guardrail results"
                description="Run an extraction on a document to see how the checks behave."
              />
            )
          }
          const tallies = new Map<string, Tally>()
          for (const { record } of ready) {
            for (const check of checksOf(record)) {
              const tally = tallies.get(check.check_id) ?? { check, passed: 0, failed: 0, skipped: 0, totalMs: 0, runs: 0 }
              tally[check.status] += 1
              tally.totalMs += check.latency_ms
              tally.runs += 1
              tallies.set(check.check_id, tally)
            }
          }
          return (
            <>
              {failed > 0 && (
                <p role="alert" className="mb-6 text-sm text-clay">
                  {failed} {failed === 1 ? 'result' : 'results'} could not be loaded and {failed === 1 ? 'is' : 'are'} missing below.
                </p>
              )}
              <Section title="Checks" note={`Aggregated over ${ready.length} document${ready.length === 1 ? '' : 's'} with a decision.`}>
                <div className="overflow-x-auto border-y border-ink/60">
                  <table className="w-full text-left text-sm">
                    <thead className="border-b border-rule text-xs tracking-wide text-muted uppercase">
                      <tr>
                        {['Check', 'Category', 'Passed', 'Failed', 'Skipped', 'Avg time'].map((h) => (
                          <th key={h} scope="col" className="py-2 pr-4 font-medium">
                            {h}
                          </th>
                        ))}
                      </tr>
                    </thead>
                    <tbody>
                      {[...tallies.values()].map((t) => (
                        <tr key={t.check.check_id} className="border-b border-rule last:border-0">
                          <td className="py-2 pr-4 font-mono text-xs">{t.check.check_id}</td>
                          <td className="py-2 pr-4">{CATEGORY_LABELS[t.check.category]}</td>
                          <td className="py-2 pr-4">{t.passed}</td>
                          <td className="py-2 pr-4">{t.failed}</td>
                          <td className="py-2 pr-4">{t.skipped}</td>
                          <td className="py-2 pr-4">{formatMs(t.totalMs / t.runs)}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              </Section>

              <Section title="Policy decisions" note="The reasons are `check_id:code` pairs recorded by the policy.">
                <ul className="divide-y divide-rule border-y border-ink/60">
                  {ready.map(({ document, record }) => (
                    <li key={document.id} className="flex flex-wrap items-center gap-x-4 gap-y-1 py-2.5">
                      <Link to={`/documents/${document.id}`} className="text-sm break-all text-cobalt underline-offset-2 hover:underline">
                        {document.filename}
                      </Link>
                      {record.decision && <DecisionBadge decision={record.decision} />}
                      <span className="font-mono text-xs text-muted">
                        {record.decision_reasons.length > 0 ? record.decision_reasons.join(', ') : 'no failed checks'}
                      </span>
                    </li>
                  ))}
                </ul>
              </Section>
            </>
          )
        }}
      </WorkspaceGate>
    </Page>
  )
}
