import { Link } from 'react-router-dom'
import { useRecords } from '../api/useRecords'
import { useWorkspace } from '../api/useWorkspace'
import { Badge } from '../components/Badge'
import { EmptyState } from '../components/EmptyState'
import { Page, Section } from '../components/PageLayout'
import { WorkspaceGate } from '../components/WorkspaceGate'
import { checkFindings, hasCheckFindings, runFinding, type Finding } from '../lib/findings'
import { humanizeField, SEVERITY_LABELS } from '../lib/outcome'

function FindingList({ findings }: { findings: Finding[] }) {
  return (
    <ul className="divide-y divide-rule border-y border-ink/60">
      {findings.map((finding, index) => (
        <li key={index} className="py-3">
          <div className="flex flex-wrap items-center gap-2">
            <Badge tone={finding.severity === 'critical' ? 'clay' : 'mustard'}>{SEVERITY_LABELS[finding.severity]}</Badge>
            {humanizeField(finding.field) && <span className="text-xs text-muted">{humanizeField(finding.field)}</span>}
          </div>
          <p className="mt-1 text-sm text-ink">{finding.message}</p>
          <Link
            to={`/documents/${finding.documentId}`}
            className="mt-1 inline-block text-sm break-all text-cobalt underline-offset-2 hover:underline"
          >
            {finding.filename}
          </Link>
        </li>
      ))}
    </ul>
  )
}

export function FindingsPage() {
  const { workspace, reload } = useWorkspace()
  const documents = workspace.state === 'ready' ? workspace.documents : []
  // Details are fetched only for documents whose summary says there is something to show.
  const withChecks = documents.filter(hasCheckFindings)
  const { records, loading, failed } = useRecords(withChecks.map((d) => d.id))

  return (
    <Page
      title="Findings"
      eyebrow="Review"
      lead="Three different kinds of problem, kept apart: values the guardrails could not verify, numbers that contradict each other inside a PDF, and runs that failed."
    >
      <WorkspaceGate workspace={workspace} reload={reload}>
        {(docs) => {
          const checks = withChecks.flatMap((d) => {
            const record = records.get(d.id)
            return record ? checkFindings(d, record) : []
          })
          const guardrail = checks.filter((f) => f.kind === 'guardrail').sort((a, b) => Number(b.severity === 'critical') - Number(a.severity === 'critical'))
          const financial = checks.filter((f) => f.kind === 'financial')
          const runs = docs.flatMap((d) => runFinding(d) ?? [])
          const expected = (pick: (d: (typeof docs)[number]) => number) => docs.reduce((n, d) => n + pick(d), 0)
          const guardrailCount = expected((d) => d.extraction?.extraction_failure_count ?? 0)
          const financialCount = expected((d) => d.extraction?.financial_finding_count ?? 0)

          if (guardrailCount + financialCount + runs.length === 0) {
            return (
              <EmptyState
                title="No findings"
                description={
                  docs.length === 0
                    ? 'Upload and extract documents to see findings here.'
                    : 'No extracted document has a problem to report.'
                }
              />
            )
          }
          const detail = (list: Finding[], count: number, empty: string) =>
            count === 0 ? (
              <p className="text-sm text-muted">{empty}</p>
            ) : loading && list.length === 0 ? (
              <p className="text-sm text-muted">Loading details…</p>
            ) : (
              <FindingList findings={list} />
            )
          return (
            <>
              {failed > 0 && (
                <p role="alert" className="mb-6 text-sm text-clay">
                  Details of {failed} {failed === 1 ? 'document' : 'documents'} could not be loaded, so some findings are missing.
                </p>
              )}
              <Section
                title={`Guardrail warnings (${guardrailCount})`}
                note="A value could not be verified against the PDF. These decide whether extracted data is trusted."
              >
                {detail(guardrail, guardrailCount, 'No guardrail warnings.')}
              </Section>
              <Section
                title={`Financial inconsistencies (${financialCount})`}
                note="The values were read correctly, but the document's own numbers do not add up. These never change the guardrail decision."
              >
                {detail(financial, financialCount, 'No financial inconsistencies.')}
              </Section>
              <Section
                title={`Failed runs (${runs.length})`}
                note="The extraction itself failed or was interrupted, so nothing was checked."
              >
                {runs.length === 0 ? <p className="text-sm text-muted">No failed runs.</p> : <FindingList findings={runs} />}
              </Section>
            </>
          )
        }}
      </WorkspaceGate>
    </Page>
  )
}
