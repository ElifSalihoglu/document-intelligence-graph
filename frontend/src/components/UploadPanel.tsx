import { useId, useRef, useState } from 'react'
import { MAX_UPLOAD_BYTES, uploadDocument, type UploadedDocument } from '../api/documents'
import { errorMessage } from '../api/useWorkspace'

type Upload = { state: 'idle' } | { state: 'uploading' } | { state: 'error'; message: string }

/** Checks the browser can do before sending; the backend remains the authority. */
function clientProblem(file: File): string | null {
  const isPdf = file.type === 'application/pdf' || file.name.toLowerCase().endsWith('.pdf')
  if (!isPdf) return 'Only PDF files can be uploaded.'
  if (file.size === 0) return 'The file is empty.'
  if (file.size > MAX_UPLOAD_BYTES) return 'The file is larger than 20 MB.'
  return null
}

export function UploadPanel({ onUploaded }: { onUploaded: (document: UploadedDocument) => void }) {
  const [upload, setUpload] = useState<Upload>({ state: 'idle' })
  const [dragging, setDragging] = useState(false)
  const input = useRef<HTMLInputElement>(null)
  const id = useId()
  const uploading = upload.state === 'uploading'

  async function onFileChosen(file: File | undefined) {
    if (!file) return
    const problem = clientProblem(file)
    if (problem) {
      setUpload({ state: 'error', message: problem })
    } else {
      setUpload({ state: 'uploading' })
      try {
        const document = await uploadDocument(file)
        setUpload({ state: 'idle' })
        onUploaded(document)
      } catch (error) {
        setUpload({ state: 'error', message: errorMessage(error) })
      }
    }
    if (input.current) input.current.value = '' // allow choosing the same file again
  }

  return (
    <div
      onDragOver={(event) => {
        event.preventDefault()
        if (!uploading) setDragging(true)
      }}
      onDragLeave={() => setDragging(false)}
      onDrop={(event) => {
        event.preventDefault()
        setDragging(false)
        if (!uploading) void onFileChosen(event.dataTransfer.files[0])
      }}
      className={`relative border border-dashed px-5 py-6 ${
        dragging ? 'border-cobalt bg-cobalt-tint' : 'border-ink/40 bg-paper-deep/50'
      }`}
    >
      <input
        ref={input}
        id={id}
        type="file"
        accept="application/pdf,.pdf"
        disabled={uploading}
        onChange={(event) => void onFileChosen(event.target.files?.[0])}
        className="peer sr-only"
      />
      <label
        htmlFor={id}
        className="inline-block cursor-pointer rounded-md border border-forest bg-forest px-3.5 py-1.5 text-sm font-medium text-paper peer-focus-visible:outline-2 peer-focus-visible:outline-offset-2 peer-focus-visible:outline-cobalt peer-disabled:cursor-not-allowed peer-disabled:opacity-50 hover:bg-forest-deep"
      >
        Upload a PDF (max 20 MB)
      </label>
      <span className="ml-3 text-sm text-muted">or drop a file here</span>
      <p className="mt-2 text-xs text-muted">
        Purchase orders, delivery notes and invoices. Uploading does not start extraction.
      </p>
      {uploading && <p className="mt-2 text-sm text-ink">Uploading…</p>}
      {upload.state === 'error' && (
        <p role="alert" className="mt-2 text-sm text-clay">
          {upload.message}
        </p>
      )}
    </div>
  )
}
