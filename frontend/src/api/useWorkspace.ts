import { useCallback, useEffect, useState } from 'react'
import { ApiError, listDocuments, type DocumentSummary } from './documents'

export type Workspace =
  | { state: 'loading' }
  | { state: 'error'; message: string }
  | { state: 'ready'; documents: DocumentSummary[] }

/** While a run is in progress the list refreshes itself, a bounded number of times. */
export const LIST_POLL_INTERVAL_MS = 4000
export const MAX_LIST_POLLS = 150

export const errorMessage = (error: unknown) =>
  error instanceof ApiError ? error.message : 'Something went wrong.'

export const isRunning = (document: DocumentSummary) =>
  document.extraction?.status === 'processing' && !document.extraction.stale

/**
 * Every document with the light view of its extraction, from one request.
 * Only the newest request may update the state: starting another (reload, poll, unmount)
 * aborts the one in flight, so a slow old response never overwrites a newer one.
 */
export function useWorkspace(): { workspace: Workspace; reload: () => void } {
  const [workspace, setWorkspace] = useState<Workspace>({ state: 'loading' })
  const [requests, setRequests] = useState(0)
  const [settled, setSettled] = useState(0)
  const [polls, setPolls] = useState(0)

  useEffect(() => {
    const controller = new AbortController()
    const { signal } = controller
    listDocuments(signal)
      .then((documents) => {
        if (!signal.aborted) setWorkspace({ state: 'ready', documents })
      })
      .catch((error: unknown) => {
        // A failed refresh keeps what is already shown; only a first load can fail visibly.
        if (!signal.aborted) {
          setWorkspace((previous) => (previous.state === 'ready' ? previous : { state: 'error', message: errorMessage(error) }))
        }
      })
      .finally(() => {
        if (!signal.aborted) setSettled((n) => n + 1)
      })
    return () => controller.abort()
  }, [requests])

  const running = workspace.state === 'ready' && workspace.documents.some(isRunning)
  useEffect(() => {
    if (!running || polls >= MAX_LIST_POLLS) return
    const timer = setTimeout(() => {
      setPolls((n) => n + 1)
      setRequests((n) => n + 1)
    }, LIST_POLL_INTERVAL_MS)
    return () => clearTimeout(timer)
  }, [running, polls, settled])

  const reload = useCallback(() => {
    setPolls(0)
    setWorkspace((previous) => (previous.state === 'error' ? { state: 'loading' } : previous))
    setRequests((n) => n + 1)
  }, [])

  return { workspace, reload }
}
