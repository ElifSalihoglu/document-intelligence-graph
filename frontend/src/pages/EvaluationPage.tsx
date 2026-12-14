import { Link } from 'react-router-dom'
import { useWorkspace } from '../api/useWorkspace'
import { EmptyState } from '../components/EmptyState'
import { Page, Section } from '../components/PageLayout'
import { WorkspaceGate } from '../components/WorkspaceGate'
import { formatCount, formatMs, formatSeconds } from '../lib/format'

const average = (values: number[]) => (values.length ? values.reduce((a, b) => a + b, 0) / values.length : null)

export function EvaluationPage() {
  const { workspace, reload } = useWorkspace()

  return (
    <Page
      title="Evaluation"
      eyebrow="Developer Tools"
      lead="Cost and latency of the extraction runs stored on this server."
    >
      <WorkspaceGate workspace={workspace} reload={reload}>
        {(documents) => {
          // The summary carries model, tokens and latencies: no per-document request is needed.
          const runs = documents.flatMap((document) =>
            document.extraction?.model ? [{ document, record: document.extraction }] : [],
          )
          if (runs.length === 0) {
            return (
              <EmptyState
                title="No model runs yet"
                description="Metrics appear after an extraction has called the model."
              />
            )
          }
          const tokens = runs.reduce((n, r) => n + (r.record.usage?.total_tokens ?? 0), 0)
          const model = average(runs.flatMap((r) => (r.record.extraction_latency_seconds == null ? [] : [r.record.extraction_latency_seconds])))
          const total = average(runs.flatMap((r) => (r.record.duration_seconds == null ? [] : [r.record.duration_seconds])))
          return (
            <>
              <Section title="Totals" note="Measured from stored runs, not estimated.">
                <dl className="grid grid-cols-2 gap-x-4 gap-y-6 sm:grid-cols-4">
                  {[
                    ['Model runs', formatCount(runs.length)],
                    ['Total tokens', formatCount(tokens)],
                    ['Avg model latency', formatSeconds(model)],
                    ['Avg run duration', formatSeconds(total)],
                  ].map(([label, value]) => (
                    <div key={label} className="border-l border-rule pl-4 first:border-l-0 first:pl-0">
                      <dt className="text-xs tracking-wide text-muted uppercase">{label}</dt>
                      <dd className="mt-1 font-serif text-3xl">{value}</dd>
                    </div>
                  ))}
                </dl>
              </Section>

              <Section title="Runs">
                <div className="overflow-x-auto border-y border-ink/60">
                  <table className="w-full text-left text-sm">
                    <thead className="border-b border-rule text-xs tracking-wide text-muted uppercase">
                      <tr>
                        {['Document', 'Model', 'Attempt', 'Tokens in / out', 'Model', 'Guardrails', 'Total'].map((h) => (
                          <th key={h} scope="col" className="py-2 pr-4 font-medium">
                            {h}
                          </th>
                        ))}
                      </tr>
                    </thead>
                    <tbody>
                      {runs.map(({ document, record }) => (
                        <tr key={document.id} className="border-b border-rule last:border-0">
                          <td className="py-2 pr-4">
                            <Link to={`/documents/${document.id}`} className="break-all text-cobalt underline-offset-2 hover:underline">
                              {document.filename}
                            </Link>
                          </td>
                          <td className="py-2 pr-4 font-mono text-xs">{record.model}</td>
                          <td className="py-2 pr-4">{record.attempt}</td>
                          <td className="py-2 pr-4">
                            {formatCount(record.usage?.input_tokens)} / {formatCount(record.usage?.output_tokens)}
                          </td>
                          <td className="py-2 pr-4">{formatSeconds(record.extraction_latency_seconds)}</td>
                          <td className="py-2 pr-4">{formatMs(record.guardrail_latency_ms)}</td>
                          <td className="py-2 pr-4">{formatSeconds(record.duration_seconds)}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              </Section>

              <p className="text-sm text-muted">
                Extraction accuracy against ground truth is not measured here: the backend has no evaluation endpoint.
              </p>
            </>
          )
        }}
      </WorkspaceGate>
    </Page>
  )
}
