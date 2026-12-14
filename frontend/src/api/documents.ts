import { RUN_STATUSES, type ExtractionSummary } from './extractions'
import { ApiError, failure, send, unexpectedResponse } from './http'
import { API_BASE_URL } from './health'

export const MAX_UPLOAD_BYTES = 20 * 1024 * 1024

export type UploadedDocument = {
  id: string
  filename: string
  size_bytes: number
  page_count: number
  sha256: string
  uploaded_at: string
}

/** A document as `GET /documents` returns it: with the light view of its extraction, if any. */
export type DocumentSummary = UploadedDocument & { extraction: ExtractionSummary | null }

export { ApiError }

export const documentFileUrl = (id: string) => `${API_BASE_URL}/documents/${id}/file`

const isDocument = (value: unknown): value is UploadedDocument => {
  const v = value as Record<string, unknown> | null
  return (
    typeof v === 'object' &&
    v !== null &&
    typeof v.id === 'string' &&
    typeof v.filename === 'string' &&
    typeof v.size_bytes === 'number' &&
    typeof v.page_count === 'number' &&
    typeof v.uploaded_at === 'string'
  )
}

const isSummary = (value: unknown): value is DocumentSummary => {
  if (!isDocument(value)) return false
  const extraction = (value as { extraction?: unknown }).extraction
  if (extraction === null) return true
  const e = extraction as Record<string, unknown> | undefined
  return typeof e === 'object' && typeof e.status === 'string' && RUN_STATUSES.includes(e.status)
}

export async function listDocuments(signal?: AbortSignal): Promise<DocumentSummary[]> {
  const response = await send('/documents', { signal })
  if (!response.ok) throw await failure(response)
  const body: unknown = await response.json().catch(() => null)
  if (!Array.isArray(body) || !body.every(isSummary)) throw unexpectedResponse()
  return body
}

/** One document, or null when it does not exist (any more). */
export async function getDocument(id: string, signal?: AbortSignal): Promise<DocumentSummary | null> {
  const response = await send(`/documents/${encodeURIComponent(id)}`, { signal })
  if (response.status === 404) return null
  if (!response.ok) throw await failure(response)
  const body: unknown = await response.json().catch(() => null)
  if (!isSummary(body)) throw unexpectedResponse()
  return body
}

export async function uploadDocument(file: File): Promise<UploadedDocument> {
  const form = new FormData()
  form.append('file', file)
  const response = await send('/documents', { method: 'POST', body: form })
  if (!response.ok) throw await failure(response)
  const body: unknown = await response.json().catch(() => null)
  if (!isDocument(body)) throw unexpectedResponse()
  return body
}

export async function deleteDocument(id: string): Promise<void> {
  const response = await send(`/documents/${encodeURIComponent(id)}`, { method: 'DELETE' })
  if (!response.ok) throw await failure(response)
}
