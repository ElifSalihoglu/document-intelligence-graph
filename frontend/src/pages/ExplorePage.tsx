import { useState } from 'react'
import { Link } from 'react-router-dom'
import type { ExtractedDocument } from '../api/extractions'
import { useRecords } from '../api/useRecords'
import { useWorkspace } from '../api/useWorkspace'
import { EmptyState, inputClass } from '../components/EmptyState'
import { Page, Section } from '../components/PageLayout'
import { WorkspaceGate } from '../components/WorkspaceGate'

const TYPE_LABELS: Record<ExtractedDocument['document_type'], string> = {
  purchase_order: 'Purchase order',
  delivery_note: 'Delivery note',
  invoice: 'Invoice',
}

const dash = (value: string | number | null | undefined) => (value == null || value === '' ? '—' : String(value))

export function ExplorePage() {
  const { workspace, reload } = useWorkspace()
  const [query, setQuery] = useState('')
  const documents = workspace.state === 'ready' ? workspace.documents : []
  // Only accepted documents hold verified data, so only their records are fetched.
  const { records, loading } = useRecords(documents.filter((d) => d.extraction?.decision === 'accepted').map((d) => d.id))

  return (
    <Page
      title="Explore"
      eyebrow="Verified data"
      lead="Browse what the guardrails accepted. Unverified and rejected extractions never appear here."
    >
      <WorkspaceGate workspace={workspace} reload={reload}>
        {() => {
          const verified = [...records].flatMap(([id, record]) => {
            const doc = record.guardrails?.verified_document
            return doc ? [{ id, doc }] : []
          })
          const pending = loading
          const q = query.trim().toLowerCase()
          const documents = verified.filter(({ doc }) =>
            !q ||
            [doc.supplier, doc.document_number, doc.purchase_order_reference ?? ''].some((v) => v.toLowerCase().includes(q)) ||
            doc.line_items.some((l) => `${l.sku ?? ''} ${l.description ?? ''}`.toLowerCase().includes(q)),
          )
          const lines = documents.flatMap(({ id, doc }) =>
            doc.line_items
              .filter((l) => !q || `${l.sku ?? ''} ${l.description ?? ''}`.toLowerCase().includes(q) || doc.supplier.toLowerCase().includes(q) || doc.document_number.toLowerCase().includes(q))
              .map((line) => ({ id, doc, line })),
          )

          if (!pending && verified.length === 0) {
            return (
              <EmptyState
                title="Nothing verified yet"
                description="Documents appear here once an extraction is accepted by the guardrails."
              />
            )
          }
          return (
            <>
              <div className="mb-6">
                <label htmlFor="explore-search" className="block text-xs font-medium text-muted">
                  Search supplier, number, reference, SKU or description
                </label>
                <input
                  id="explore-search"
                  type="search"
                  value={query}
                  onChange={(event) => setQuery(event.target.value)}
                  className={`mt-1 w-full max-w-md ${inputClass}`}
                />
              </div>

              <Section
                title={`Verified documents (${documents.length})`}
                note="A purchase order reference links an invoice or delivery note to its order."
              >
                {documents.length === 0 ? (
                  <p className="text-sm text-muted">No verified document matches.</p>
                ) : (
                  <div className="overflow-x-auto border-y border-ink/60">
                    <table className="w-full text-left text-sm">
                      <thead className="border-b border-rule text-xs tracking-wide text-muted uppercase">
                        <tr>
                          {['Type', 'Number', 'Supplier', 'Date', 'Total', 'Order ref.'].map((h) => (
                            <th key={h} scope="col" className="py-2 pr-4 font-medium">
                              {h}
                            </th>
                          ))}
                        </tr>
                      </thead>
                      <tbody>
                        {documents.map(({ id, doc }) => (
                          <tr key={id} className="border-b border-rule last:border-0">
                            <td className="py-2 pr-4">{TYPE_LABELS[doc.document_type]}</td>
                            <td className="py-2 pr-4">
                              <Link to={`/documents/${id}`} className="text-cobalt underline-offset-2 hover:underline">
                                {doc.document_number}
                              </Link>
                            </td>
                            <td className="py-2 pr-4">{doc.supplier}</td>
                            <td className="py-2 pr-4">{doc.date}</td>
                            <td className="py-2 pr-4">
                              {dash(doc.total_amount)} {doc.currency ?? ''}
                            </td>
                            <td className="py-2 pr-4">{dash(doc.purchase_order_reference)}</td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                )}
              </Section>

              <Section title={`Line items (${lines.length})`}>
                {lines.length === 0 ? (
                  <p className="text-sm text-muted">No line item matches.</p>
                ) : (
                  <div className="overflow-x-auto border-y border-ink/60">
                    <table className="w-full text-left text-sm">
                      <thead className="border-b border-rule text-xs tracking-wide text-muted uppercase">
                        <tr>
                          {['SKU', 'Description', 'Qty', 'Unit price', 'Total', 'Document'].map((h) => (
                            <th key={h} scope="col" className="py-2 pr-4 font-medium">
                              {h}
                            </th>
                          ))}
                        </tr>
                      </thead>
                      <tbody>
                        {lines.map(({ id, doc, line }, index) => (
                          <tr key={`${id}-${index}`} className="border-b border-rule last:border-0">
                            <td className="py-2 pr-4">{dash(line.sku)}</td>
                            <td className="py-2 pr-4">{dash(line.description)}</td>
                            <td className="py-2 pr-4">{dash(line.quantity)}</td>
                            <td className="py-2 pr-4">{dash(line.unit_price)}</td>
                            <td className="py-2 pr-4">{dash(line.line_total)}</td>
                            <td className="py-2 pr-4">
                              <Link to={`/documents/${id}`} className="text-cobalt underline-offset-2 hover:underline">
                                {doc.document_number}
                              </Link>
                            </td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                )}
              </Section>

              <p className="text-sm text-muted">
                A relationship graph is not available yet: the backend does not build one from verified data.
              </p>
            </>
          )
        }}
      </WorkspaceGate>
    </Page>
  )
}
