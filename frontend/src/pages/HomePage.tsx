import { Link, useNavigate } from 'react-router-dom'
import { useWorkspace } from '../api/useWorkspace'
import { DecisionBadge, RunBadge } from '../components/Badge'
import { EmptyState } from '../components/EmptyState'
import { Page, Section } from '../components/PageLayout'
import { UploadPanel } from '../components/UploadPanel'
import { WorkspaceGate } from '../components/WorkspaceGate'
import { formatCount } from '../lib/format'
import { decisionOf, runView } from '../lib/outcome'
import { summarize } from '../lib/stats'

function Figure({ label, value }: { label: string; value: number }) {
  return (
    <div className="border-l border-rule pl-4 first:border-l-0 first:pl-0">
      <dt className="text-xs tracking-wide text-muted uppercase">{label}</dt>
      <dd className="mt-1 font-serif text-3xl text-ink">{formatCount(value)}</dd>
    </div>
  )
}

export function HomePage() {
  const { workspace, reload } = useWorkspace()
  const navigate = useNavigate()

  return (
    <Page
      title="Home"
      eyebrow="Document Intelligence"
      lead="Upload purchase orders, delivery notes and invoices. An AI model reads them, and deterministic checks verify every value against the PDF."
    >
      <div className="mb-10">
        <UploadPanel onUploaded={(doc) => navigate(`/documents/${doc.id}`)} />
      </div>

      <WorkspaceGate workspace={workspace} reload={reload}>
        {(documents) => {
          if (documents.length === 0) {
            return (
              <EmptyState
                title="No documents yet"
                description="Upload your first PDF above. Statistics and documents needing review will appear here."
              />
            )
          }
          const summary = summarize(documents)
          const attention = documents.filter(({ extraction }) => {
            const run = runView(extraction)
            const decision = decisionOf(extraction)
            return run === 'failed' || run === 'interrupted' || decision === 'requires_review' || decision === 'rejected'
          })
          return (
            <>
              <Section title="At a glance" note="Counted from the documents stored on this server.">
                <dl className="grid grid-cols-2 gap-x-4 gap-y-6 sm:grid-cols-4 xl:grid-cols-8">
                  <Figure label="Documents" value={summary.documents} />
                  <Figure label="Pages" value={summary.pages} />
                  <Figure label="Not started" value={summary.notStarted} />
                  <Figure label="Extracting" value={summary.processing} />
                  <Figure label="Verified" value={summary.verified} />
                  <Figure label="Needs review" value={summary.needsReview} />
                  <Figure label="Rejected" value={summary.rejected} />
                  <Figure label="Run failed" value={summary.failed} />
                </dl>
              </Section>

              <Section
                title="Needs attention"
                note="Documents that need review, were rejected by the guardrails, or whose run failed."
              >
                {attention.length === 0 ? (
                  <p className="text-sm text-muted">Nothing needs attention right now.</p>
                ) : (
                  <ul className="divide-y divide-rule border-y border-ink/60">
                    {attention.map((document) => {
                      const decision = decisionOf(document.extraction)
                      const message = document.extraction?.issue_message ?? document.extraction?.error?.message
                      return (
                        <li key={document.id} className="flex flex-wrap items-center gap-x-4 gap-y-1 py-3">
                          <Link
                            to={`/documents/${document.id}`}
                            className="font-medium break-all text-cobalt underline-offset-2 hover:underline"
                          >
                            {document.filename}
                          </Link>
                          <RunBadge view={runView(document.extraction)} />
                          {decision && <DecisionBadge decision={decision} />}
                          {message && <p className="basis-full text-sm text-muted">{message}</p>}
                        </li>
                      )
                    })}
                  </ul>
                )}
              </Section>
            </>
          )
        }}
      </WorkspaceGate>
    </Page>
  )
}
