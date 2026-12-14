import { useCallback, useEffect, useRef, useState } from 'react'
import { ApiError } from './http'
import { getExtraction, startExtraction, type ExtractionRecord } from './extractions'

export const POLL_INTERVAL_MS = 2000
/** Polling gives up after this many polls (about 7 minutes; the backend's own deadline is 5). */
export const MAX_POLLS = 200
/** A poll that fails this many times in a row replaces the last known state with an error. */
export const MAX_POLL_FAILURES = 3

export type ExtractionView =
  | { state: 'loading' }
  | { state: 'ready'; record: ExtractionRecord | null }
  | { state: 'error'; message: string }

export type StartState =
  | { state: 'idle' }
  | { state: 'starting' }
  | { state: 'error'; message: string; status: number | undefined }

const messageOf = (error: unknown) => (error instanceof ApiError ? error.message : 'Something went wrong.')

/**
 * The extraction of one document: loads it, starts runs, and polls while one is in progress.
 * Remount (key) it to switch documents. `hasRun` comes from the document's summary: when it
 * is false there is nothing to read, so no request (and no 404) is made until a run is started.
 *
 * Races: at most one read is in flight (the next poll is armed only after the previous one
 * settled), a read superseded by a start or reload is aborted and ignored, and polling pauses
 * while a start is pending so an old read cannot overwrite the result of the start.
 */
export function useExtraction(documentId: string, hasRun: boolean) {
  const [view, setView] = useState<ExtractionView>(hasRun ? { state: 'loading' } : { state: 'ready', record: null })
  const [start, setStart] = useState<StartState>({ state: 'idle' })
  const [reads, setReads] = useState(0)
  const [settled, setSettled] = useState(0)
  const [polls, setPolls] = useState(0)
  const [reconnecting, setReconnecting] = useState(false)
  const failures = useRef(0)
  const reading = useRef<AbortController | null>(null)
  const starting = useRef(false)

  const record = view.state === 'ready' ? view.record : null
  const running = record?.status === 'processing' && !record.stale
  const pollingStopped = running && polls >= MAX_POLLS
  const isStarting = start.state === 'starting'

  useEffect(() => {
    if (!hasRun && reads === 0) return
    const controller = new AbortController()
    reading.current = controller
    const { signal } = controller
    getExtraction(documentId, signal)
      .then((next) => {
        if (signal.aborted) return
        failures.current = 0
        setReconnecting(false)
        setView({ state: 'ready', record: next })
      })
      .catch((error: unknown) => {
        if (signal.aborted) return
        failures.current += 1
        // A shown state survives a few failed polls; it is replaced only by a persistent failure.
        const keep = failures.current < MAX_POLL_FAILURES
        setReconnecting(keep)
        setView((previous) => (keep && previous.state === 'ready' ? previous : { state: 'error', message: messageOf(error) }))
      })
      .finally(() => {
        if (!signal.aborted) setSettled((n) => n + 1)
      })
    return () => controller.abort()
  }, [documentId, hasRun, reads])

  useEffect(() => {
    if (!running || pollingStopped || isStarting) return
    const timer = setTimeout(() => {
      setPolls((n) => n + 1)
      setReads((n) => n + 1)
    }, POLL_INTERVAL_MS)
    return () => clearTimeout(timer)
  }, [running, pollingStopped, isStarting, settled])

  const reload = useCallback(() => {
    setPolls(0)
    failures.current = 0
    setReconnecting(false)
    setView({ state: 'loading' })
    setReads((n) => n + 1)
  }, [])

  const run = useCallback(
    async (force = false) => {
      if (starting.current) return // a double click must not start two runs
      starting.current = true
      reading.current?.abort() // an older read must not overwrite what this start returns
      setStart({ state: 'starting' })
      try {
        const next = await startExtraction(documentId, force)
        setPolls(0)
        failures.current = 0
        setReconnecting(false)
        setView({ state: 'ready', record: next })
        setStart({ state: 'idle' })
      } catch (error) {
        setStart({ state: 'error', message: messageOf(error), status: error instanceof ApiError ? error.status : undefined })
      } finally {
        starting.current = false
      }
    },
    [documentId],
  )

  return { view, record, start, run, reload, polling: running && !pollingStopped, pollingStopped, reconnecting }
}
