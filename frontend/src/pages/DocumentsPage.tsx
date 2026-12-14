import { useMemo, useState } from 'react'
import { Link } from 'react-router-dom'
import { deleteDocument, documentFileUrl, type DocumentSummary } from '../api/documents'
import { errorMessage, useWorkspace } from '../api/useWorkspace'
import { DecisionBadge, RunBadge } from '../components/Badge'
import { buttonClass, EmptyState, inputClass } from '../components/EmptyState'
import { Page } from '../components/PageLayout'
import { UploadPanel } from '../components/UploadPanel'
import { formatDateTime, formatSize, pageCount } from '../lib/format'
import { DECISION_LABELS, decisionOf, RUN_LABELS, runView } from '../lib/outcome'

const NO_ITEMS: DocumentSummary[] = []
const RUN_FILTERS = ['none', 'processing', 'completed', 'failed', 'skipped'] as const
const DECISION_FILTERS = ['accepted', 'requires_review', 'rejected'] as const

function matches(document: DocumentSummary, query: string, run: string, decision: string) {
  if (query && !document.filename.toLowerCase().includes(query.toLowerCase())) return false
  if (run && runView(document.extraction) !== run) return false
  if (decision && decisionOf(document.extraction) !== decision) return false
  return true
}

export function DocumentsPage() {
  const { workspace, reload } = useWorkspace()
  const [query, setQuery] = useState('')
  const [run, setRun] = useState('')
  const [decision, setDecision] = useState('')
  const [confirming, setConfirming] = useState<string | null>(null)
  const [deleting, setDeleting] = useState<string | null>(null)
  const [deleteError, setDeleteError] = useState<string | null>(null)

  const items = workspace.state === 'ready' ? workspace.documents : NO_ITEMS
  const visible = useMemo(
    () => items.filter((document) => matches(document, query.trim(), run, decision)),
    [items, query, run, decision],
  )
  const filtering = Boolean(query.trim() || run || decision)

  async function onDelete(id: string) {
    setDeleting(id)
    setDeleteError(null)
    try {
      await deleteDocument(id)
      setConfirming(null)
      reload()
    } catch (error) {
      setDeleteError(errorMessage(error))
    } finally {
      setDeleting(null)
    }
  }

  return (
    <Page
      title="Documents"
      eyebrow="Library"
      lead="Every uploaded PDF, with the state of its extraction and the guardrail verdict kept apart."
    >
      <div className="mb-8">
        <UploadPanel onUploaded={reload} />
      </div>

      {workspace.state === 'loading' && (
        <EmptyState title="Loading documents…" description="Fetching the document list." />
      )}
      {workspace.state === 'error' && (
        <EmptyState title="Could not load documents" description={workspace.message}>
          <button type="button" onClick={reload} className={`mt-4 ${buttonClass}`}>
            Retry
          </button>
        </EmptyState>
      )}
      {workspace.state === 'ready' && items.length === 0 && (
        <EmptyState
          title="No documents"
          description="Uploaded purchase orders, delivery notes and invoices will be listed here."
        />
      )}
      {workspace.state === 'ready' && items.length > 0 && (
        <section aria-label="Uploaded documents">
          <div className="mb-4 flex flex-wrap items-end gap-3">
            <div>
              <label htmlFor="doc-search" className="block text-xs font-medium text-muted">
                Search by file name
              </label>
              <input
                id="doc-search"
                type="search"
                value={query}
                onChange={(event) => setQuery(event.target.value)}
                className={`mt-1 w-56 ${inputClass}`}
              />
            </div>
            <div>
              <label htmlFor="run-filter" className="block text-xs font-medium text-muted">
                Run status
              </label>
              <select
                id="run-filter"
                value={run}
                onChange={(event) => setRun(event.target.value)}
                className={`mt-1 ${inputClass}`}
              >
                <option value="">All</option>
                {RUN_FILTERS.map((value) => (
                  <option key={value} value={value}>
                    {RUN_LABELS[value]}
                  </option>
                ))}
              </select>
            </div>
            <div>
              <label htmlFor="decision-filter" className="block text-xs font-medium text-muted">
                Guardrail decision
              </label>
              <select
                id="decision-filter"
                value={decision}
                onChange={(event) => setDecision(event.target.value)}
                className={`mt-1 ${inputClass}`}
              >
                <option value="">All</option>
                {DECISION_FILTERS.map((value) => (
                  <option key={value} value={value}>
                    {DECISION_LABELS[value]}
                  </option>
                ))}
              </select>
            </div>
            <p className="ml-auto text-sm text-muted" aria-live="polite">
              {filtering ? `${visible.length} of ${items.length}` : items.length}{' '}
              {items.length === 1 ? 'document' : 'documents'}
            </p>
          </div>

          {deleteError && (
            <p role="alert" className="mb-2 text-sm text-clay">
              {deleteError}
            </p>
          )}

          {visible.length === 0 ? (
            <EmptyState title="No matches" description="No document fits the search and filters." />
          ) : (
            <div className="border-y border-ink/60">
              {/* Below sm the table becomes stacked blocks: one document per block. */}
              <table className="block w-full text-left text-sm sm:table">
                <thead className="sr-only sm:not-sr-only sm:table-header-group sm:border-b sm:border-rule sm:text-xs sm:tracking-wide sm:text-muted sm:uppercase">
                  <tr>
                    <th scope="col" className="py-2 pr-4 font-medium">
                      Document
                    </th>
                    <th scope="col" className="px-4 py-2 font-medium">
                      Run
                    </th>
                    <th scope="col" className="px-4 py-2 font-medium">
                      Guardrails
                    </th>
                    <th scope="col" className="py-2 pl-4 font-medium">
                      <span className="sr-only">Actions</span>
                    </th>
                  </tr>
                </thead>
                <tbody className="block sm:table-row-group">
                  {visible.map((doc) => {
                    const extraction = doc.extraction
                    const decisionValue = decisionOf(extraction)
                    return (
                      <tr key={doc.id} className="block border-b border-rule py-3 last:border-0 sm:table-row sm:py-0">
                        <td className="block py-1 sm:table-cell sm:py-3 sm:pr-4 sm:align-top">
                          <Link
                            to={`/documents/${doc.id}`}
                            className="font-medium break-all text-cobalt underline-offset-2 hover:underline"
                          >
                            {doc.filename}
                          </Link>
                          <p className="mt-0.5 text-xs text-muted">
                            {pageCount(doc.page_count)} · {formatSize(doc.size_bytes)} ·{' '}
                            {formatDateTime(doc.uploaded_at)}
                          </p>
                        </td>
                        <td className="mr-4 inline-block py-1 sm:table-cell sm:px-4 sm:py-3 sm:align-top">
                          <span className="mr-1.5 text-xs text-muted sm:hidden">Run</span>
                          <RunBadge view={runView(extraction)} />
                        </td>
                        <td className="inline-block py-1 sm:table-cell sm:px-4 sm:py-3 sm:align-top">
                          <span className="mr-1.5 text-xs text-muted sm:hidden">Guardrails</span>
                          {decisionValue ? (
                            <DecisionBadge decision={decisionValue} />
                          ) : (
                            <span className="text-muted">—</span>
                          )}
                        </td>
                        <td className="block pt-2 pb-1 sm:table-cell sm:py-3 sm:pl-4 sm:align-top">
                          <div className="flex flex-wrap gap-2 sm:justify-end">
                            <a
                              href={documentFileUrl(doc.id)}
                              target="_blank"
                              rel="noopener noreferrer"
                              aria-label={`View ${doc.filename}`}
                              className={buttonClass}
                            >
                              View
                            </a>
                            {confirming === doc.id ? (
                              <>
                                <button
                                  type="button"
                                  disabled={deleting === doc.id}
                                  onClick={() => void onDelete(doc.id)}
                                  aria-label={`Confirm delete ${doc.filename}`}
                                  className="inline-flex items-center rounded-md border border-clay bg-clay px-3 py-1.5 text-sm font-medium text-paper hover:opacity-90 disabled:opacity-50"
                                >
                                  {deleting === doc.id ? 'Deleting…' : 'Confirm delete'}
                                </button>
                                <button
                                  type="button"
                                  disabled={deleting === doc.id}
                                  onClick={() => setConfirming(null)}
                                  className={buttonClass}
                                >
                                  Cancel
                                </button>
                              </>
                            ) : (
                              <button
                                type="button"
                                onClick={() => {
                                  setDeleteError(null)
                                  setConfirming(doc.id)
                                }}
                                aria-label={`Delete ${doc.filename}`}
                                className={`${buttonClass} text-clay`}
                              >
                                Delete
                              </button>
                            )}
                          </div>
                        </td>
                      </tr>
                    )
                  })}
                </tbody>
              </table>
            </div>
          )}
        </section>
      )}
    </Page>
  )
}
