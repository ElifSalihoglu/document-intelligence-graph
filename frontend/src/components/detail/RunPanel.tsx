import { useState } from 'react'
import type { ExtractionView, StartState } from '../../api/useExtraction'
import type { ExtractionRecord } from '../../api/extractions'
import { formatDateTime, formatSeconds } from '../../lib/format'
import { ERROR_KIND_LABELS, runView } from '../../lib/outcome'
import { RunBadge } from '../Badge'
import { buttonClass, primaryButtonClass } from '../EmptyState'

type Props = {
  view: ExtractionView
  record: ExtractionRecord | null
  start: StartState
  run: (force?: boolean) => Promise<void>
  reload: () => void
  pollingStopped: boolean
  reconnecting: boolean
  /** From GET /capabilities: false when the server cannot run extractions; null when unknown. */
  available: boolean | null
}

function StartError({ start }: { start: Extract<StartState, { state: 'error' }> }) {
  const unavailable = start.status === 503
  return (
    <p role="alert" className="mt-3 text-sm text-clay">
      {unavailable ? `Extraction is not available right now. ${start.message}` : start.message}
    </p>
  )
}

/** The state of the extraction *run*. The guardrail verdict is shown separately. */
export function RunPanel({ view, record, start, run, reload, pollingStopped, reconnecting, available }: Props) {
  const [confirmingRerun, setConfirmingRerun] = useState(false)
  const starting = start.state === 'starting'
  const unavailable = available === false // every button that would start a paid run is off
  const retriesExhausted = start.state === 'error' && start.status === 409

  let body
  if (view.state === 'loading') {
    body = <p className="text-sm text-muted">Loading the extraction state…</p>
  } else if (view.state === 'error') {
    body = (
      <>
        <p role="alert" className="text-sm text-clay">
          {view.message}
        </p>
        <button type="button" onClick={reload} className={`mt-3 ${buttonClass}`}>
          Retry
        </button>
      </>
    )
  } else if (!record) {
    body = (
      <>
        <p className="text-sm text-muted">
          No data has been extracted from this document yet. Starting sends the PDF to the configured AI
          model, which is a paid call.
        </p>
        <button
          type="button"
          disabled={starting || unavailable}
          onClick={() => void run()}
          className={`mt-3 ${primaryButtonClass}`}
        >
          {starting ? 'Starting…' : 'Extract data'}
        </button>
      </>
    )
  } else if (record.status === 'processing' && !record.stale) {
    body = (
      <div aria-live="polite">
        <p className="flex items-center gap-2 text-sm text-ink">
          <span
            aria-hidden="true"
            className="size-3.5 rounded-full border-2 border-cobalt border-t-transparent motion-safe:animate-spin"
          />
          Reading the document with the AI model…
        </p>
        <p className="mt-1 text-xs text-muted">Started {formatDateTime(record.started_at)}. This page updates by itself.</p>
        {reconnecting && <p className="mt-1 text-xs text-mustard-deep">Connection problem. Trying again…</p>}
        {pollingStopped && (
          <>
            <p className="mt-2 text-sm text-mustard-deep">Still running after several minutes. Automatic updates paused.</p>
            <button type="button" onClick={reload} className={`mt-2 ${buttonClass}`}>
              Check again
            </button>
          </>
        )}
      </div>
    )
  } else if (record.status === 'processing') {
    body = (
      <>
        <p className="text-sm text-ink">The last run was interrupted before it finished (for example by a restart).</p>
        <button
          type="button"
          disabled={starting || unavailable}
          onClick={() => void run()}
          className={`mt-3 ${primaryButtonClass}`}
        >
          {starting ? 'Starting…' : 'Retry extraction'}
        </button>
      </>
    )
  } else if (record.status === 'failed') {
    const kind = record.error ? (ERROR_KIND_LABELS[record.error.kind] ?? 'The run failed.') : 'The run failed.'
    body = (
      <>
        <p className="text-sm text-ink">{kind}</p>
        {record.error && <p className="mt-1 text-sm text-muted">{record.error.message}</p>}
        <p className="mt-1 text-xs text-muted">Attempt {record.attempt}.</p>
        <div className="mt-3 flex flex-wrap gap-2">
          <button type="button" disabled={starting || unavailable} onClick={() => void run()} className={primaryButtonClass}>
            {starting ? 'Starting…' : 'Retry extraction'}
          </button>
          {retriesExhausted && (
            <button type="button" disabled={starting || unavailable} onClick={() => void run(true)} className={buttonClass}>
              Retry anyway
            </button>
          )}
        </div>
        {retriesExhausted && (
          <p className="mt-2 text-xs text-muted">Automatic retries are used up. Retrying anyway makes another paid call.</p>
        )}
      </>
    )
  } else {
    const skipped = record.status === 'skipped'
    body = (
      <>
        <p className="text-sm text-ink">
          {skipped
            ? 'The PDF failed a pre-check, so the AI model was never called.'
            : `The model read the document${record.finished_at ? ` on ${formatDateTime(record.finished_at)}` : ''}.`}
        </p>
        <p className="mt-1 text-xs text-muted">
          Attempt {record.attempt} · took {formatSeconds(record.duration_seconds)}
        </p>
        {confirmingRerun ? (
          <div className="mt-3 flex flex-wrap items-center gap-2">
            <span className="text-sm text-muted">Run again? This makes another paid call and replaces the result.</span>
            <button
              type="button"
              disabled={starting}
              onClick={() => {
                setConfirmingRerun(false)
                void run(true)
              }}
              className={primaryButtonClass}
            >
              Confirm run again
            </button>
            <button type="button" onClick={() => setConfirmingRerun(false)} className={buttonClass}>
              Cancel
            </button>
          </div>
        ) : (
          <button
            type="button"
            disabled={starting || unavailable}
            onClick={() => setConfirmingRerun(true)}
            className={`mt-3 ${buttonClass}`}
          >
            Run again
          </button>
        )}
      </>
    )
  }

  return (
    <section aria-labelledby="run-heading" className="border-b border-rule pb-6">
      <div className="flex items-center justify-between gap-3">
        <h2 id="run-heading" className="font-serif text-lg">
          Extraction run
        </h2>
        {view.state === 'ready' && <RunBadge view={runView(record)} />}
      </div>
      <div className="mt-2">{body}</div>
      {unavailable && (
        <p className="mt-3 border-l-2 border-mustard bg-mustard-tint px-3 py-2 text-sm text-mustard-deep">
          Extraction is not available on this server: no AI model is configured. Existing results can still be viewed.
        </p>
      )}
      {start.state === 'error' && <StartError start={start} />}
    </section>
  )
}
