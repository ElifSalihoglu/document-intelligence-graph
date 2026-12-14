import { render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, describe, expect, it, vi } from 'vitest'
import type { DocumentSummary } from '../api/documents'
import { DocumentsPage } from './DocumentsPage'

const doc = (overrides: Partial<DocumentSummary> = {}): DocumentSummary => ({
  id: '11111111-1111-4111-8111-111111111111',
  filename: 'invoice.pdf',
  size_bytes: 2541,
  page_count: 1,
  sha256: 'a'.repeat(64),
  uploaded_at: '2026-01-05T10:00:00.000000Z',
  extraction: null,
  ...overrides,
})

const json = (body: unknown, status = 200) =>
  new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } })

type Handler = (url: string, init?: RequestInit) => Promise<Response> | Response

function mockBackend(handler: Handler) {
  const fn = vi.fn(async (url: string, init?: RequestInit) => handler(url, init))
  vi.stubGlobal('fetch', fn)
  return fn
}

const pdf = (name = 'invoice.pdf') => new File(['%PDF-1.4'], name, { type: 'application/pdf' })

afterEach(() => vi.unstubAllGlobals())

// The page links to document details, so it needs a router.
const renderPage = () =>
  render(
    <MemoryRouter>
      <DocumentsPage />
    </MemoryRouter>,
  )

describe('document list', () => {
  it('shows a loading state, then the documents', async () => {
    mockBackend(() => json([doc({ filename: 'a.pdf' }), doc({ id: 'b', filename: 'b.pdf' })]))
    renderPage()

    expect(screen.getByText('Loading documents…')).toBeInTheDocument()
    expect(await screen.findByText('a.pdf')).toBeInTheDocument()
    expect(screen.getByText('b.pdf')).toBeInTheDocument()
    expect(screen.queryByText('Loading documents…')).not.toBeInTheDocument()
  })

  it('shows an empty state', async () => {
    mockBackend(() => json([]))
    renderPage()
    expect(await screen.findByRole('heading', { name: 'No documents' })).toBeInTheDocument()
  })

  it('shows the error and recovers on retry', async () => {
    const fetchMock = mockBackend(() => json([doc()]))
    fetchMock.mockRejectedValueOnce(new TypeError('Failed to fetch'))
    const user = userEvent.setup()
    renderPage()

    expect(await screen.findByText('Could not load documents')).toBeInTheDocument()
    expect(screen.getByText('Cannot reach the backend.')).toBeInTheDocument()

    await user.click(screen.getByRole('button', { name: 'Retry' }))
    expect(await screen.findByText('invoice.pdf')).toBeInTheDocument()
  })

  it('reports a backend error message and an unexpected response', async () => {
    mockBackend(() => json({ detail: 'The database is unavailable.' }, 503))
    const { unmount } = renderPage()
    expect(await screen.findByText('The database is unavailable.')).toBeInTheDocument()
    unmount()

    mockBackend(() => json({ status: 'ok' }))
    renderPage()
    expect(await screen.findByText('The backend returned an unexpected response.')).toBeInTheDocument()
  })

  it('links View to the PDF in a new tab', async () => {
    mockBackend(() => json([doc()]))
    renderPage()

    const link = await screen.findByRole('link', { name: 'View invoice.pdf' })
    expect(link).toHaveAttribute('href', `/api/documents/${doc().id}/file`)
    expect(link).toHaveAttribute('target', '_blank')
    expect(link).toHaveAttribute('rel', expect.stringContaining('noopener'))
  })
})

describe('upload', () => {
  it('uploads the chosen PDF as multipart and refreshes the list', async () => {
    let stored: DocumentSummary[] = []
    const fetchMock = mockBackend((_url, init) => {
      if (init?.method === 'POST') {
        stored = [doc()]
        return json(stored[0], 201)
      }
      return json(stored)
    })
    const user = userEvent.setup()
    renderPage()
    await screen.findByText('No documents')

    await user.upload(screen.getByLabelText(/Upload a PDF/), pdf())

    expect(await screen.findByText('invoice.pdf')).toBeInTheDocument()
    const post = fetchMock.mock.calls.find(([, init]) => init?.method === 'POST')
    expect(post?.[0]).toBe('/api/documents')
    expect((post?.[1]?.body as FormData).get('file')).toBeInstanceOf(File)
  })

  it('shows the pending state while uploading', async () => {
    let finish: (r: Response) => void = () => {}
    mockBackend((_url, init) =>
      init?.method === 'POST' ? new Promise<Response>((resolve) => (finish = resolve)) : json([]),
    )
    const user = userEvent.setup()
    renderPage()
    await screen.findByText('No documents')

    await user.upload(screen.getByLabelText(/Upload a PDF/), pdf())

    expect(screen.getByText('Uploading…')).toBeInTheDocument()
    expect(screen.getByLabelText(/Upload a PDF/)).toBeDisabled()
    finish(json(doc(), 201))
    expect(await screen.findByLabelText(/Upload a PDF/)).toBeEnabled()
  })

  it('shows the server error for a rejected upload and keeps the list', async () => {
    mockBackend((_url, init) =>
      init?.method === 'POST'
        ? json({ detail: 'This file has already been uploaded.' }, 409)
        : json([doc()]),
    )
    const user = userEvent.setup()
    renderPage()
    await screen.findByText('invoice.pdf')

    await user.upload(screen.getByLabelText(/Upload a PDF/), pdf('again.pdf'))

    expect(await screen.findByRole('alert')).toHaveTextContent('already been uploaded')
    expect(screen.getByText('invoice.pdf')).toBeInTheDocument()
  })

  it.each([
    ['not a PDF', new File(['hello'], 'notes.txt', { type: 'text/plain' }), 'Only PDF files'],
    ['empty', new File([], 'empty.pdf', { type: 'application/pdf' }), 'The file is empty.'],
    [
      'too large',
      new File([new Uint8Array(20 * 1024 * 1024 + 1)], 'big.pdf', { type: 'application/pdf' }),
      'larger than 20 MB',
    ],
  ])('rejects a %s file without calling the backend', async (_name, file, message) => {
    const fetchMock = mockBackend(() => json([]))
    const user = userEvent.setup({ applyAccept: false })
    renderPage()
    await screen.findByText('No documents')

    await user.upload(screen.getByLabelText(/Upload a PDF/), file)

    expect(await screen.findByRole('alert')).toHaveTextContent(message)
    expect(fetchMock.mock.calls.filter(([, init]) => init?.method === 'POST')).toHaveLength(0)
  })
})

describe('delete', () => {
  it('asks for confirmation, deletes and refreshes', async () => {
    let stored = [doc()]
    const fetchMock = mockBackend((_url, init) => {
      if (init?.method === 'DELETE') {
        stored = []
        return new Response(null, { status: 204 })
      }
      return json(stored)
    })
    const user = userEvent.setup()
    renderPage()
    await screen.findByText('invoice.pdf')

    await user.click(screen.getByRole('button', { name: 'Delete invoice.pdf' }))
    expect(fetchMock.mock.calls.some(([, init]) => init?.method === 'DELETE')).toBe(false)
    await user.click(screen.getByRole('button', { name: 'Confirm delete invoice.pdf' }))

    expect(await screen.findByRole('heading', { name: 'No documents' })).toBeInTheDocument()
    expect(fetchMock).toHaveBeenCalledWith(`/api/documents/${doc().id}`, { method: 'DELETE' })
  })

  it('can cancel the confirmation', async () => {
    const fetchMock = mockBackend(() => json([doc()]))
    const user = userEvent.setup()
    renderPage()
    await screen.findByText('invoice.pdf')

    await user.click(screen.getByRole('button', { name: 'Delete invoice.pdf' }))
    await user.click(screen.getByRole('button', { name: 'Cancel' }))

    expect(screen.getByRole('button', { name: 'Delete invoice.pdf' })).toBeInTheDocument()
    expect(fetchMock.mock.calls.some(([, init]) => init?.method === 'DELETE')).toBe(false)
  })

  it('shows an error and keeps the document when deleting fails', async () => {
    mockBackend((_url, init) =>
      init?.method === 'DELETE' ? json({ detail: 'Document not found.' }, 404) : json([doc()]),
    )
    const user = userEvent.setup()
    renderPage()
    await screen.findByText('invoice.pdf')

    await user.click(screen.getByRole('button', { name: 'Delete invoice.pdf' }))
    await user.click(screen.getByRole('button', { name: 'Confirm delete invoice.pdf' }))

    const alert = await screen.findByRole('alert')
    expect(alert).toHaveTextContent('Document not found.')
    const row = screen.getByText('invoice.pdf').closest('tr')!
    expect(within(row).getByRole('button', { name: 'Confirm delete invoice.pdf' })).toBeEnabled()
  })
})
