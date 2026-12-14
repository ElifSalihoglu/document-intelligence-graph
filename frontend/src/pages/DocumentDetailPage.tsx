import { useEffect, useState, type ReactNode } from 'react'
import { Link, useParams } from 'react-router-dom'
import { documentFileUrl, getDocument, type DocumentSummary } from '../api/documents'
import { useCapabilities } from '../api/useCapabilities'
import { useExtraction } from '../api/useExtraction'
import { errorMessage } from '../api/useWorkspace'
import { ExtractedData } from '../components/detail/ExtractedData'
import { GuardrailPanel } from '../components/detail/GuardrailPanel'
import { RunPanel } from '../components/detail/RunPanel'
import { TechnicalDetails } from '../components/detail/TechnicalDetails'
import { buttonClass, EmptyState } from '../components/EmptyState'
import { Page } from '../components/PageLayout'
import { formatDateTime, formatSize, pageCount } from '../lib/format'

type Doc =
  | { state: 'loading' }
  | { state: 'error'; message: string }
  | { state: 'missing' }
  | { state: 'ready'; document: DocumentSummary }

export function DocumentDetailPage() {
  const { id = '' } = useParams()
  return <DocumentDetail key={id} id={id} />
}

function DocumentDetail({ id }: { id: string }) {
  const [doc, setDoc] = useState<Doc>({ state: 'loading' })
  const [attempt, setAttempt] = useState(0)

  useEffect(() => {
    const controller = new AbortController()
    getDocument(id, controller.signal)
      .then((document) => {
        if (!controller.signal.aborted) setDoc(document ? { state: 'ready', document } : { state: 'missing' })
      })
      .catch((error: unknown) => {
        if (!controller.signal.aborted) setDoc({ state: 'error', message: errorMessage(error) })
      })
    return () => controller.abort()
  }, [id, attempt])

  const back = (
    <Link to="/documents" className={buttonClass}>
      ← All documents
    </Link>
  )

  if (doc.state !== 'ready') {
    return (
      <Page title="Document" eyebrow="Documents" actions={back}>
        {doc.state === 'loading' && <EmptyState title="Loading document…" description="Fetching the document." />}
        {doc.state === 'missing' && (
          <EmptyState title="Document not found" description="It may have been deleted." />
        )}
        {doc.state === 'error' && (
          <EmptyState title="Could not load the document" description={doc.message}>
            <button
              type="button"
              className={`mt-4 ${buttonClass}`}
              onClick={() => {
                setDoc({ state: 'loading' })
                setAttempt((n) => n + 1)
              }}
            >
              Retry
            </button>
          </EmptyState>
        )}
      </Page>
    )
  }

  return <Loaded document={doc.document} back={back} />
}

function Loaded({ document, back }: { document: DocumentSummary; back: ReactNode }) {
  const extraction = useExtraction(document.id, document.extraction !== null)
  const capabilities = useCapabilities()
  const [pdfPage, setPdfPage] = useState(1)
  const { record } = extraction

  return (
    <Page
      title={document.filename}
      eyebrow="Document"
      lead={`${pageCount(document.page_count)} · ${formatSize(document.size_bytes)} · uploaded ${formatDateTime(document.uploaded_at)}`}
      actions={back}
    >
      <div className="grid gap-8 lg:grid-cols-2">
        <div className="lg:sticky lg:top-20 lg:h-[calc(100vh-8rem)]">
          <iframe
            title={`PDF of ${document.filename}`}
            src={`${documentFileUrl(document.id)}#page=${pdfPage}`}
            className="h-[70vh] w-full border border-ink/40 bg-paper-deep lg:h-full"
          />
        </div>
        <div className="min-w-0">
          <RunPanel
            view={extraction.view}
            record={record}
            start={extraction.start}
            run={extraction.run}
            reload={extraction.reload}
            pollingStopped={extraction.pollingStopped}
            reconnecting={extraction.reconnecting}
            available={capabilities.state === 'ready' ? capabilities.capabilities.extraction.available : null}
          />
          <GuardrailPanel record={record} />
          {record && <ExtractedData record={record} onPage={setPdfPage} />}
          {record && <TechnicalDetails record={record} />}
        </div>
      </div>
    </Page>
  )
}
