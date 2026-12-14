import { act, render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter, Route, Routes } from 'react-router-dom'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { MAX_POLLS, MAX_POLL_FAILURES, POLL_INTERVAL_MS } from '../api/useExtraction'
import {
  accepted,
  doc,
  docId,
  failedRun,
  json,
  mockBackend,
  needsReview,
  record,
  rejected,
  requested,
} from '../test/fixtures'
import { DocumentDetailPage } from './DocumentDetailPage'

function renderDetail(n = 1) {
  return render(
    <MemoryRouter initialEntries={[`/documents/${docId(n)}`]}>
      <Routes>
        <Route path="/documents/:id" element={<DocumentDetailPage />} />
      </Routes>
    </MemoryRouter>,
  )
}

const posts = (fetchMock: ReturnType<typeof mockBackend>) =>
  fetchMock.mock.calls.filter(([, init]) => init?.method === 'POST').map(([url]) => url)

beforeEach(() => vi.useFakeTimers({ shouldAdvanceTime: true }))
afterEach(() => {
  vi.useRealTimers()
  vi.unstubAllGlobals()
})

const setup = () => userEvent.setup({ advanceTimers: vi.advanceTimersByTime })
const run = () => screen.getByRole('region', { name: 'Extraction run' })
const decision = () => screen.getByRole('region', { name: 'Guardrail decision' })

describe('starting and polling', () => {
  it('starts an extraction, polls while it runs, then shows the finished result', async () => {
    let current = record(1, { status: 'processing' })
    const fetchMock = mockBackend({ documents: [doc(1)], onPost: () => json(current, 202) })
    const user = setup()
    renderDetail()

    expect(await within(await screen.findByRole('region', { name: 'Extraction run' })).findByText('Not started')).toBeInTheDocument()
    expect(decision()).toHaveTextContent('No decision yet')

    await user.click(screen.getByRole('button', { name: 'Extract data' }))
    expect(await screen.findByText(/Reading the document with the AI model/)).toBeInTheDocument()
    expect(posts(fetchMock)).toEqual([`/api/documents/${docId(1)}/extract`])

    // The next poll finds the finished run.
    current = accepted(1)
    fetchMock.mockImplementation(async (url: string) =>
      url.endsWith('/extraction') ? json(current) : json([doc(1)]),
    )
    await act(() => vi.advanceTimersByTimeAsync(POLL_INTERVAL_MS + 50))

    expect(await within(run()).findByText('Finished')).toBeInTheDocument()
    expect(within(decision()).getByText('Verified')).toBeInTheDocument()
    expect(screen.getByRole('heading', { name: 'Verified data' })).toBeInTheDocument()
    expect(screen.getByText('INV-1')).toBeInTheDocument()
  })

  it('does not poll once the run is finished', async () => {
    const fetchMock = mockBackend({ documents: [doc(1)], extractions: { 1: accepted(1) } })
    renderDetail()
    await within(await screen.findByRole('region', { name: 'Extraction run' })).findByText('Finished')
    const calls = fetchMock.mock.calls.length

    await act(() => vi.advanceTimersByTimeAsync(POLL_INTERVAL_MS * 3))

    expect(fetchMock.mock.calls.length).toBe(calls)
  })
})

describe('guardrail decision is separate from the run status', () => {
  it('shows a completed run with a rejected decision and no data', async () => {
    mockBackend({ documents: [doc(1)], extractions: { 1: rejected(1) } })
    renderDetail()

    expect(await within(await screen.findByRole('region', { name: 'Extraction run' })).findByText('Finished')).toBeInTheDocument()
    expect(within(decision()).getByText('Rejected')).toBeInTheDocument()
    expect(within(decision()).getByText('The document tries to instruct the model.')).toBeInTheDocument()
    expect(screen.getByText(/rejected extractions are discarded/)).toBeInTheDocument()
    expect(screen.queryByText('INV-1')).not.toBeInTheDocument()
  })

  it('labels a review candidate as unverified, explains each problem, and offers no approval', async () => {
    mockBackend({ documents: [doc(1)], extractions: { 1: needsReview(1) } })
    renderDetail()

    expect(await screen.findByRole('heading', { name: 'Unverified candidate data' })).toBeInTheDocument()
    expect(screen.getByText(/not verified/)).toBeInTheDocument()
    expect(screen.getByText('CAND-1')).toBeInTheDocument()
    expect(within(decision()).getByText('Needs review')).toBeInTheDocument()
    expect(within(decision()).getByText('The quoted text was not found on the page.')).toBeInTheDocument()
    expect(within(decision()).getByText('The total does not match the lines.')).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: /approve|accept|confirm/i })).not.toBeInTheDocument()
  })

  it('shows "Not stated" instead of inventing a missing value', async () => {
    mockBackend({ documents: [doc(1)], extractions: { 1: accepted(1) } })
    renderDetail()
    await screen.findByRole('heading', { name: 'Verified data' })
    expect(screen.getAllByText('Not stated').length).toBeGreaterThan(0) // tax and discount are null
  })

  it('jumps the PDF to the page of a quoted evidence', async () => {
    mockBackend({ documents: [doc(1)], extractions: { 1: accepted(1) } })
    const user = setup()
    renderDetail()

    const frame = await screen.findByTitle('PDF of file1.pdf')
    expect(frame).toHaveAttribute('src', `/api/documents/${docId(1)}/file#page=1`)
    await user.click(await screen.findByText('Evidence quoted from the PDF'))
    await user.click(screen.getByRole('button', { name: 'Show page 2 in the PDF' }))
    expect(screen.getByTitle('PDF of file1.pdf')).toHaveAttribute('src', `/api/documents/${docId(1)}/file#page=2`)
  })
})

describe('technical details', () => {
  it('are collapsed by default and hold model, usage, latency, decision and checks', async () => {
    mockBackend({ documents: [doc(1)], extractions: { 1: needsReview(1) } })
    const user = setup()
    renderDetail()

    const summary = await screen.findByText('Technical details')
    const details = summary.closest('details')!
    expect(details).not.toHaveAttribute('open')

    await user.click(summary)
    expect(details).toHaveAttribute('open')
    // Token counts follow the user's locale, so compare against the same formatting.
    const tokens = (1000).toLocaleString()
    for (const text of ['test-model', tokens, '4.50 s', 'grounding.identifier:quote_not_found', 'financial.consistency']) {
      expect(within(details).getAllByText(text, { exact: false }).length).toBeGreaterThan(0)
    }
  })
})

describe('failures and retries', () => {
  it('explains a failed run and retries without force', async () => {
    const fetchMock = mockBackend({
      documents: [doc(1)],
      extractions: { 1: failedRun(1) },
      onPost: () => json(record(1, { status: 'processing' }), 202),
    })
    const user = setup()
    renderDetail()

    expect(await within(await screen.findByRole('region', { name: 'Extraction run' })).findByText('Failed')).toBeInTheDocument()
    expect(within(run()).getByText('The model did not answer in time.')).toBeInTheDocument()
    expect(within(decision()).getByText(/no decision/)).toBeInTheDocument()

    await user.click(screen.getByRole('button', { name: 'Retry extraction' }))
    expect(await screen.findByText(/Reading the document/)).toBeInTheDocument()
    expect(posts(fetchMock)).toEqual([`/api/documents/${docId(1)}/extract`])
  })

  it('offers a forced retry only after the automatic retries are used up', async () => {
    const fetchMock = mockBackend({
      documents: [doc(1)],
      extractions: { 1: failedRun(1) },
      onPost: (url) =>
        url.includes('force=true')
          ? json(record(1, { status: 'processing' }), 202)
          : json({ detail: 'Automatic retries are used up; repeat with force=true to run it again.' }, 409),
    })
    const user = setup()
    renderDetail()

    await user.click(await screen.findByRole('button', { name: 'Retry extraction' }))
    expect(await screen.findByRole('alert')).toHaveTextContent('Automatic retries are used up')
    await user.click(screen.getByRole('button', { name: 'Retry anyway' }))

    expect(await screen.findByText(/Reading the document/)).toBeInTheDocument()
    expect(posts(fetchMock)).toEqual([
      `/api/documents/${docId(1)}/extract`,
      `/api/documents/${docId(1)}/extract?force=true`,
    ])
  })

  it.each([
    [503, 'Extraction is not configured.', /not available/],
    [429, 'Too many extractions are running; try again shortly.', /Too many extractions/],
  ])('shows the backend refusal (HTTP %i) without changing the state', async (status, detail, expected) => {
    mockBackend({ documents: [doc(1)], onPost: () => json({ detail }, status) })
    const user = setup()
    renderDetail()

    await user.click(await screen.findByRole('button', { name: 'Extract data' }))

    expect(await screen.findByRole('alert')).toHaveTextContent(expected)
    expect(screen.getByRole('button', { name: 'Extract data' })).toBeEnabled()
  })

  it('asks before re-running a finished extraction, then forces it', async () => {
    const fetchMock = mockBackend({
      documents: [doc(1)],
      extractions: { 1: accepted(1) },
      onPost: () => json(record(1, { status: 'processing' }), 202),
    })
    const user = setup()
    renderDetail()

    await user.click(await screen.findByRole('button', { name: 'Run again' }))
    expect(posts(fetchMock)).toEqual([])
    await user.click(screen.getByRole('button', { name: 'Confirm run again' }))

    expect(posts(fetchMock)).toEqual([`/api/documents/${docId(1)}/extract?force=true`])
  })

  it('offers a retry for an interrupted run', async () => {
    mockBackend({ documents: [doc(1)], extractions: { 1: record(1, { status: 'processing', stale: true }) } })
    renderDetail()
    expect(await screen.findByText(/interrupted/)).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Retry extraction' })).toBeInTheDocument()
  })
})

describe('document lookup', () => {
  it('says when the document does not exist', async () => {
    mockBackend({ documents: [doc(2)] })
    renderDetail(1)
    expect(await screen.findByRole('heading', { name: 'Document not found' })).toBeInTheDocument()
  })

  it('shows a failed extraction lookup with a retry instead of an empty panel', async () => {
    const fetchMock = mockBackend({ documents: [doc(1)], extractions: { 1: accepted(1) } })
    const healthy = fetchMock.getMockImplementation()!
    fetchMock.mockImplementation(async (url: string, init?: RequestInit) =>
      url.endsWith('/extraction') ? json({ detail: 'The database is unavailable.' }, 503) : healthy(url, init),
    )
    renderDetail()
    expect(await within(await screen.findByRole('region', { name: 'Extraction run' })).findByRole('alert')).toHaveTextContent(
      'The database is unavailable.',
    )
    expect(screen.getByRole('button', { name: 'Retry' })).toBeInTheDocument()
  })
})

describe('requests', () => {
  it('reads the one document and its extraction, not the whole list', async () => {
    const fetchMock = mockBackend({ documents: [doc(1), doc(2)], extractions: { 1: accepted(1) } })
    renderDetail()
    await screen.findByRole('heading', { name: 'Verified data' })

    expect(requested(fetchMock).sort()).toEqual([
      `GET /api/capabilities`,
      `GET /api/documents/${docId(1)}`,
      `GET /api/documents/${docId(1)}/extraction`,
    ])
  })
})

describe('a document without a run', () => {
  it('makes no extraction request at all, so there is no 404', async () => {
    const fetchMock = mockBackend({ documents: [doc(1)] })
    renderDetail()
    await screen.findByRole('button', { name: 'Extract data' })

    expect(requested(fetchMock).filter((r) => r.includes('/extraction'))).toEqual([])
  })

  it('reads the extraction once a run was started', async () => {
    const fetchMock = mockBackend({ documents: [doc(1)], onPost: () => json(record(1, { status: 'processing' }), 202) })
    const user = setup()
    renderDetail()

    await user.click(await screen.findByRole('button', { name: 'Extract data' }))
    await screen.findByText(/Reading the document/)
    await act(() => vi.advanceTimersByTimeAsync(POLL_INTERVAL_MS + 50))

    expect(requested(fetchMock).filter((r) => r.includes('/extraction')).length).toBeGreaterThan(0)
  })
})

describe('capabilities', () => {
  it('disables every button that would start a paid run when extraction is not configured', async () => {
    mockBackend({
      documents: [doc(1)],
      capabilities: { available: false, reason: 'model_not_configured' },
    })
    renderDetail()

    expect(await screen.findByText(/Extraction is not available on this server/)).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Extract data' })).toBeDisabled()
  })

  it('still shows an existing result, with re-running disabled', async () => {
    mockBackend({
      documents: [doc(1)],
      extractions: { 1: accepted(1) },
      capabilities: { available: false, reason: 'model_not_configured' },
    })
    renderDetail()

    expect(await screen.findByRole('heading', { name: 'Verified data' })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Run again' })).toBeDisabled()
  })

  it('does not block extraction when the capabilities cannot be read', async () => {
    const fetchMock = mockBackend({ documents: [doc(1)] })
    const healthy = fetchMock.getMockImplementation()!
    fetchMock.mockImplementation(async (url: string, init?: RequestInit) =>
      url === '/api/capabilities' ? json({ detail: 'nope' }, 500) : healthy(url, init),
    )
    renderDetail()
    expect(await screen.findByRole('button', { name: 'Extract data' })).toBeEnabled()
  })
})

describe('polling robustness', () => {
  const processing = () => record(1, { status: 'processing' })

  /** A backend whose extraction read can be made to fail, and whose run keeps processing. */
  function flakyBackend() {
    const state = { failing: false }
    const fetchMock = mockBackend({ documents: [doc(1)], extractions: { 1: processing() } })
    const healthy = fetchMock.getMockImplementation()!
    fetchMock.mockImplementation(async (url: string, init?: RequestInit) =>
      state.failing && url.endsWith('/extraction') ? json({ detail: 'The database is unavailable.' }, 503) : healthy(url, init),
    )
    return { state, fetchMock }
  }

  it('keeps the shown state through a few failed polls and recovers', async () => {
    const { state } = flakyBackend()
    renderDetail()
    await screen.findByText(/Reading the document/)

    state.failing = true
    await act(() => vi.advanceTimersByTimeAsync(POLL_INTERVAL_MS + 50))
    expect(await screen.findByText(/Connection problem/)).toBeInTheDocument()
    expect(screen.getByText(/Reading the document/)).toBeInTheDocument()

    state.failing = false
    await act(() => vi.advanceTimersByTimeAsync(POLL_INTERVAL_MS + 50))
    await vi.waitFor(() => expect(screen.queryByText(/Connection problem/)).not.toBeInTheDocument())
    expect(screen.queryByRole('alert')).not.toBeInTheDocument()
  })

  it('shows the error after repeated failures instead of polling forever', async () => {
    const { state, fetchMock } = flakyBackend()
    renderDetail()
    await screen.findByText(/Reading the document/)

    state.failing = true
    for (let i = 0; i < MAX_POLL_FAILURES; i++) await act(() => vi.advanceTimersByTimeAsync(POLL_INTERVAL_MS + 50))

    expect(await screen.findByRole('alert')).toHaveTextContent('The database is unavailable.')
    const calls = fetchMock.mock.calls.length
    await act(() => vi.advanceTimersByTimeAsync(POLL_INTERVAL_MS * 3))
    expect(fetchMock.mock.calls.length).toBe(calls)
  })

  it('stops polling, and cancels the read in flight, when the page is left', async () => {
    const fetchMock = mockBackend({ documents: [doc(1)], extractions: { 1: processing() } })
    const signals: AbortSignal[] = []
    const healthy = fetchMock.getMockImplementation()!
    fetchMock.mockImplementation(async (url: string, init?: RequestInit) => {
      if (url.endsWith('/extraction') && init?.signal) signals.push(init.signal)
      return healthy(url, init)
    })
    const { unmount } = renderDetail()
    await screen.findByText(/Reading the document/)
    await act(() => vi.advanceTimersByTimeAsync(POLL_INTERVAL_MS + 50)) // one poll is made

    unmount()
    const calls = fetchMock.mock.calls.length
    await act(() => vi.advanceTimersByTimeAsync(POLL_INTERVAL_MS * 5))

    expect(fetchMock.mock.calls.length).toBe(calls)
    expect(signals.every((signal) => signal.aborted)).toBe(true)
  })

  it('gives up after a bounded number of polls and offers a manual check', async () => {
    const fetchMock = mockBackend({ documents: [doc(1)], extractions: { 1: processing() } })
    renderDetail()
    await screen.findByText(/Reading the document/)

    for (let i = 0; i < MAX_POLLS + 2; i++) await act(() => vi.advanceTimersByTimeAsync(POLL_INTERVAL_MS + 10))

    expect(await screen.findByText(/Automatic updates paused/)).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Check again' })).toBeInTheDocument()
    const calls = fetchMock.mock.calls.length
    await act(() => vi.advanceTimersByTimeAsync(POLL_INTERVAL_MS * 5))
    expect(fetchMock.mock.calls.length).toBe(calls)
  }, 30_000)
})

describe('starting', () => {
  it('starts only one run when the button is pressed twice', async () => {
    let release: (response: Response) => void = () => {}
    const fetchMock = mockBackend({
      documents: [doc(1)],
      onPost: () => new Promise<Response>((resolve) => (release = resolve)),
    })
    const user = setup()
    renderDetail()

    await user.dblClick(await screen.findByRole('button', { name: 'Extract data' }))
    release(json(record(1, { status: 'processing' }), 202))

    expect(await screen.findByText(/Reading the document/)).toBeInTheDocument()
    expect(posts(fetchMock)).toHaveLength(1)
  })
})
