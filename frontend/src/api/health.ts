export const API_BASE_URL = (import.meta.env.VITE_API_BASE_URL || '/api').replace(/\/+$/, '')

export const HEALTH_TIMEOUT_MS = 5000

export type HealthErrorKind = 'timeout' | 'network' | 'http' | 'invalid'

export class HealthError extends Error {
  readonly kind: HealthErrorKind

  constructor(kind: HealthErrorKind, message: string) {
    super(message)
    this.name = 'HealthError'
    this.kind = kind
  }
}

/** Calls GET /health. Resolves when the backend reports status "ok"; otherwise throws HealthError. */
export async function checkHealth(signal?: AbortSignal, timeoutMs = HEALTH_TIMEOUT_MS): Promise<void> {
  const timeout = AbortSignal.timeout(timeoutMs)
  const combined = signal ? AbortSignal.any([signal, timeout]) : timeout

  let response: Response
  try {
    response = await fetch(`${API_BASE_URL}/health`, { signal: combined })
  } catch (error) {
    if (signal?.aborted) throw error // caller cancelled; not a backend problem
    if (timeout.aborted) {
      throw new HealthError('timeout', `Backend did not respond within ${timeoutMs / 1000}s.`)
    }
    throw new HealthError('network', 'Cannot reach the backend.')
  }

  if (!response.ok) {
    throw new HealthError('http', `Backend returned HTTP ${response.status}.`)
  }

  let body: unknown
  try {
    body = await response.json()
  } catch {
    throw new HealthError('invalid', 'Backend returned a response that is not valid JSON.')
  }

  if (typeof body !== 'object' || body === null || (body as { status?: unknown }).status !== 'ok') {
    throw new HealthError('invalid', 'Backend returned an unexpected health response.')
  }
}
