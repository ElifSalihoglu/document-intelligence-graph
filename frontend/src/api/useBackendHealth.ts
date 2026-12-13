import { useCallback, useEffect, useState } from 'react'
import { checkHealth, HealthError } from './health'

export type BackendHealth =
  | { state: 'loading' }
  | { state: 'ok' }
  | { state: 'error'; message: string }

export function useBackendHealth(): { health: BackendHealth; retry: () => void } {
  const [health, setHealth] = useState<BackendHealth>({ state: 'loading' })
  const [attempt, setAttempt] = useState(0)

  useEffect(() => {
    const controller = new AbortController()
    checkHealth(controller.signal)
      .then(() => setHealth({ state: 'ok' }))
      .catch((error: unknown) => {
        if (controller.signal.aborted) return
        const message = error instanceof HealthError ? error.message : 'Unexpected error.'
        setHealth({ state: 'error', message })
      })
    return () => controller.abort()
  }, [attempt])

  const retry = useCallback(() => {
    setHealth({ state: 'loading' })
    setAttempt((n) => n + 1)
  }, [])

  return { health, retry }
}
