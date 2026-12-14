import { API_BASE_URL } from './health'

/** An error whose message is safe to show to the user. */
export class ApiError extends Error {
  readonly status: number | undefined

  constructor(message: string, status?: number) {
    super(message)
    this.name = 'ApiError'
    this.status = status
  }
}

export async function send(path: string, init?: RequestInit): Promise<Response> {
  try {
    return await fetch(`${API_BASE_URL}${path}`, init)
  } catch (error) {
    if (init?.signal?.aborted) throw error // the caller cancelled; not a backend problem
    throw new ApiError('Cannot reach the backend.')
  }
}

export async function failure(response: Response): Promise<ApiError> {
  // The proxy rejects oversized bodies itself, with an HTML page.
  if (response.status === 413) return new ApiError('The file is larger than 20 MB.', 413)
  try {
    const body: unknown = await response.json()
    const detail = (body as { detail?: unknown }).detail
    if (typeof detail === 'string') return new ApiError(detail, response.status)
  } catch {
    // not JSON; fall through to the generic message
  }
  return new ApiError(`The request failed (HTTP ${response.status}).`, response.status)
}

export const unexpectedResponse = () => new ApiError('The backend returned an unexpected response.')
