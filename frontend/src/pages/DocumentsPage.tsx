import { useCallback, useEffect, useRef, useState } from 'react'
import {
  ApiError,
  deleteDocument,
  documentFileUrl,
  listDocuments,
  MAX_UPLOAD_BYTES,
  uploadDocument,
  type UploadedDocument,
} from '../api/documents'
import { EmptyState } from '../components/EmptyState'
import { Page } from '../components/PageLayout'

type List =
  | { state: 'loading' }
  | { state: 'error'; message: string }
  | { state: 'ready'; documents: UploadedDocument[] }

type Upload = { state: 'idle' } | { state: 'uploading' } | { state: 'error'; message: string }

const button = 'rounded-md border border-slate-300 px-2 py-1 text-sm text-slate-700 hover:bg-slate-100'

const errorMessage = (error: unknown) =>
  error instanceof ApiError ? error.message : 'Something went wrong.'

function formatSize(bytes: number) {
  if (bytes < 1024 * 1024) return `${Math.max(1, Math.round(bytes / 1024))} KB`
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`
}

/** Checks the browser can do before sending; the backend remains the authority. */
function clientProblem(file: File): string | null {
  const isPdf = file.type === 'application/pdf' || file.name.toLowerCase().endsWith('.pdf')
  if (!isPdf) return 'Only PDF files can be uploaded.'
  if (file.size === 0) return 'The file is empty.'
  if (file.size > MAX_UPLOAD_BYTES) return 'The file is larger than 20 MB.'
  return null
}

export function DocumentsPage() {
  const [list, setList] = useState<List>({ state: 'loading' })
  const [upload, setUpload] = useState<Upload>({ state: 'idle' })
  const [confirming, setConfirming] = useState<string | null>(null)
  const [deleting, setDeleting] = useState<string | null>(null)
  const [deleteError, setDeleteError] = useState<string | null>(null)
  const [attempt, setAttempt] = useState(0)
  const input = useRef<HTMLInputElement>(null)

  useEffect(() => {
    const controller = new AbortController()
    listDocuments(controller.signal)
      .then((documents) => setList({ state: 'ready', documents }))
      .catch((error: unknown) => {
        if (!controller.signal.aborted) setList({ state: 'error', message: errorMessage(error) })
      })
    return () => controller.abort()
  }, [attempt])

  const reload = useCallback(() => setAttempt((n) => n + 1), [])

  async function onFileChosen(file: File | undefined) {
    if (!file) return
    const problem = clientProblem(file)
    if (problem) {
      setUpload({ state: 'error', message: problem })
    } else {
      setUpload({ state: 'uploading' })
      try {
        await uploadDocument(file)
        setUpload({ state: 'idle' })
        reload()
      } catch (error) {
        setUpload({ state: 'error', message: errorMessage(error) })
      }
    }
    if (input.current) input.current.value = '' // allow choosing the same file again
  }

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
    <Page title="Documents">
      <div className="mb-6">
        <label className="block text-sm font-medium text-slate-700" htmlFor="pdf-upload">
          Upload a PDF (max 20 MB)
        </label>
        <input
          ref={input}
          id="pdf-upload"
          type="file"
          accept="application/pdf,.pdf"
          disabled={upload.state === 'uploading'}
          onChange={(event) => void onFileChosen(event.target.files?.[0])}
          className="mt-1 block text-sm text-slate-600"
        />
        {upload.state === 'uploading' && <p className="mt-2 text-sm text-slate-600">Uploading…</p>}
        {upload.state === 'error' && (
          <p role="alert" className="mt-2 text-sm text-red-700">
            {upload.message}
          </p>
        )}
      </div>

      {list.state === 'loading' && (
        <EmptyState title="Loading documents…" description="Fetching the document list." />
      )}
      {list.state === 'error' && (
        <EmptyState title="Could not load documents" description={list.message}>
          <button type="button" onClick={reload} className={`mt-4 ${button}`}>
            Retry
          </button>
        </EmptyState>
      )}
      {list.state === 'ready' && list.documents.length === 0 && (
        <EmptyState
          title="No documents"
          description="Uploaded purchase orders, delivery notes and invoices will be listed here."
        />
      )}
      {list.state === 'ready' && list.documents.length > 0 && (
        <section>
          <h2 className="mb-2 text-base font-semibold text-slate-900">Uploaded documents</h2>
          {deleteError && (
            <p role="alert" className="mb-2 text-sm text-red-700">
              {deleteError}
            </p>
          )}
          <div className="overflow-x-auto rounded-lg border border-slate-200 bg-white">
            <table className="w-full text-left text-sm">
              <thead className="border-b border-slate-200 text-slate-500">
                <tr>
                  <th className="px-4 py-2 font-medium">File</th>
                  <th className="px-4 py-2 font-medium">Pages</th>
                  <th className="px-4 py-2 font-medium">Size</th>
                  <th className="px-4 py-2 font-medium">Uploaded</th>
                  <th className="px-4 py-2 font-medium">
                    <span className="sr-only">Actions</span>
                  </th>
                </tr>
              </thead>
              <tbody>
                {list.documents.map((doc) => (
                  <tr key={doc.id} className="border-b border-slate-100 last:border-0">
                    <td className="px-4 py-2 break-all">{doc.filename}</td>
                    <td className="px-4 py-2">{doc.page_count}</td>
                    <td className="px-4 py-2">{formatSize(doc.size_bytes)}</td>
                    <td className="px-4 py-2">{new Date(doc.uploaded_at).toLocaleString()}</td>
                    <td className="flex gap-2 px-4 py-2">
                      <a
                        href={documentFileUrl(doc.id)}
                        target="_blank"
                        rel="noopener noreferrer"
                        aria-label={`View ${doc.filename}`}
                        className={button}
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
                            className="rounded-md bg-red-600 px-2 py-1 text-sm text-white hover:bg-red-700 disabled:opacity-50"
                          >
                            {deleting === doc.id ? 'Deleting…' : 'Confirm delete'}
                          </button>
                          <button
                            type="button"
                            disabled={deleting === doc.id}
                            onClick={() => setConfirming(null)}
                            className={button}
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
                          className={button}
                        >
                          Delete
                        </button>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </section>
      )}
    </Page>
  )
}
