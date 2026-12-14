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

/** An error whose message is safe to show to the user. */
export class ApiError extends Error {
  constructor(message: string) {
    super(message)
    this.name = 'ApiError'
  }
}

export const documentFileUrl = (id: string) => `${API_BASE_URL}/documents/${id}/file`

async function send(path: string, init?: RequestInit): Promise<Response> {
  try {
    return await fetch(`${API_BASE_URL}${path}`, init)
  } catch (error) {
    if (init?.signal?.aborted) throw error // the caller cancelled; not a backend problem
    throw new ApiError('Cannot reach the backend.')
  }
}

async function failure(response: Response): Promise<ApiError> {
  // The proxy rejects oversized bodies itself, with an HTML page.
  if (response.status === 413) return new ApiError('The file is larger than 20 MB.')
  try {
    const body: unknown = await response.json()
    const detail = (body as { detail?: unknown }).detail
    if (typeof detail === 'string') return new ApiError(detail)
  } catch {
    // not JSON; fall through to the generic message
  }
  return new ApiError(`The request failed (HTTP ${response.status}).`)
}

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

export async function listDocuments(signal?: AbortSignal): Promise<UploadedDocument[]> {
  const response = await send('/documents', { signal })
  if (!response.ok) throw await failure(response)
  const body: unknown = await response.json().catch(() => null)
  if (!Array.isArray(body) || !body.every(isDocument)) {
    throw new ApiError('The backend returned an unexpected response.')
  }
  return body
}

export async function uploadDocument(file: File): Promise<UploadedDocument> {
  const form = new FormData()
  form.append('file', file)
  const response = await send('/documents', { method: 'POST', body: form })
  if (!response.ok) throw await failure(response)
  const body: unknown = await response.json().catch(() => null)
  if (!isDocument(body)) throw new ApiError('The backend returned an unexpected response.')
  return body
}

export async function deleteDocument(id: string): Promise<void> {
  const response = await send(`/documents/${encodeURIComponent(id)}`, { method: 'DELETE' })
  if (!response.ok) throw await failure(response)
}
