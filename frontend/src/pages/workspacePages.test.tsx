import { render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import type { ReactElement } from 'react'
import { MemoryRouter, Route, Routes } from 'react-router-dom'
import { afterEach, describe, expect, it, vi } from 'vitest'
import {
  accepted,
  doc,
  docId,
  extracted,
  failedRun,
  json,
  mockBackend,
  needsReview,
  rejected,
  requested,
} from '../test/fixtures'
import { AssistantPage } from './AssistantPage'
import { DocumentsPage } from './DocumentsPage'
import { EvaluationPage } from './EvaluationPage'
import { ExplorePage } from './ExplorePage'
import { FindingsPage } from './FindingsPage'
import { GuardrailsPage } from './GuardrailsPage'
import { HomePage } from './HomePage'

const renderPage = (page: ReactElement) => render(<MemoryRouter>{page}</MemoryRouter>)

// One document per outcome: file1 verified, file2 needs review, file3 rejected, file4 run failed,
// file5 not started.
const documents = [1, 2, 3, 4, 5].map((n) => doc(n))
const extractions = { 1: accepted(1), 2: needsReview(2), 3: rejected(3), 4: failedRun(4) }
const backend = () => mockBackend({ documents, extractions })

afterEach(() => vi.unstubAllGlobals())

describe('Home', () => {
  it('shows real counts and the documents that need attention, once everything is loaded', async () => {
    backend()
    renderPage(<HomePage />)

    const glance = await screen.findByRole('region', { name: 'At a glance' })
    const figure = (label: string) => within(glance).getByText(label).nextElementSibling
    expect(figure('Documents')).toHaveTextContent('5')
    expect(figure('Verified')).toHaveTextContent('1')
    expect(figure('Needs review')).toHaveTextContent('1')
    expect(figure('Rejected')).toHaveTextContent('1')
    expect(figure('Run failed')).toHaveTextContent('1')

    const attention = screen.getByRole('region', { name: 'Needs attention' })
    for (const name of ['file2.pdf', 'file3.pdf', 'file4.pdf']) {
      expect(within(attention).getByRole('link', { name })).toBeInTheDocument()
    }
    expect(within(attention).queryByRole('link', { name: 'file1.pdf' })).not.toBeInTheDocument()
    expect(within(attention).queryByRole('link', { name: 'file5.pdf' })).not.toBeInTheDocument()
  })

  it('says so when nothing needs attention and when there are no documents', async () => {
    mockBackend({ documents: [doc(1)], extractions: { 1: accepted(1) } })
    const { unmount } = renderPage(<HomePage />)
    expect(await screen.findByText('Nothing needs attention right now.')).toBeInTheDocument()
    unmount()

    mockBackend({ documents: [] })
    renderPage(<HomePage />)
    expect(await screen.findByText('No documents yet')).toBeInTheDocument()
  })

  it('opens the document after an upload so extraction can be started there', async () => {
    mockBackend({ documents: [doc(1)] })
    const user = userEvent.setup()
    render(
      <MemoryRouter>
        <Routes>
          <Route path="/" element={<HomePage />} />
          <Route path="/documents/:id" element={<p>detail page</p>} />
        </Routes>
      </MemoryRouter>,
    )

    await user.upload(await screen.findByLabelText(/Upload a PDF/), new File(['%PDF-1.4'], 'a.pdf', { type: 'application/pdf' }))

    expect(await screen.findByText('detail page')).toBeInTheDocument()
  })

  it('reports a load failure with a retry', async () => {
    vi.stubGlobal('fetch', vi.fn().mockRejectedValue(new TypeError('Failed to fetch')))
    renderPage(<HomePage />)
    expect(await screen.findByText('Could not load the data')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Retry' })).toBeInTheDocument()
  })
})

describe('requests', () => {
  it.each([
    ['Home', <HomePage />],
    ['Documents', <DocumentsPage />],
    ['Evaluation', <EvaluationPage />],
  ])('%s reads the document list once and no extraction', async (_name, page) => {
    const fetchMock = backend()
    renderPage(page)
    await screen.findAllByRole('link', { name: /file\d\.pdf/ })

    expect(requested(fetchMock)).toEqual(['GET /api/documents'])
  })

  it('Explore fetches only the accepted documents, Guardrails only those with a decision', async () => {
    const explore = backend()
    const { unmount } = renderPage(<ExplorePage />)
    await screen.findAllByRole('link', { name: 'INV-1' })
    expect(requested(explore)).toEqual(['GET /api/documents', `GET /api/documents/${docId(1)}/extraction`])
    unmount()

    const guardrails = backend()
    renderPage(<GuardrailsPage />)
    await screen.findByText('Policy decisions')
    expect(requested(guardrails).filter((r) => r.endsWith('/extraction')).sort()).toEqual(
      [1, 2, 3].map((n) => `GET /api/documents/${docId(n)}/extraction`),
    )
  })
})

describe('Documents list filters', () => {
  it('keeps run status and guardrail decision in separate columns and filters by each', async () => {
    backend()
    const user = userEvent.setup()
    renderPage(<DocumentsPage />)

    const row = async (name: string) => (await screen.findByRole('link', { name })).closest('tr')!
    const rejectedRow = await row('file3.pdf')
    await vi.waitFor(() => expect(within(rejectedRow).getByText('Finished')).toBeInTheDocument())
    expect(within(rejectedRow).getByText('Rejected')).toBeInTheDocument()
    expect(within(await row('file4.pdf')).getByText('Failed')).toBeInTheDocument()

    await user.selectOptions(screen.getByLabelText('Guardrail decision'), 'requires_review')
    expect(screen.getByRole('link', { name: 'file2.pdf' })).toBeInTheDocument()
    expect(screen.queryByRole('link', { name: 'file3.pdf' })).not.toBeInTheDocument()

    await user.selectOptions(screen.getByLabelText('Guardrail decision'), '')
    await user.selectOptions(screen.getByLabelText('Run status'), 'failed')
    expect(screen.getByRole('link', { name: 'file4.pdf' })).toBeInTheDocument()
    expect(screen.queryByRole('link', { name: 'file2.pdf' })).not.toBeInTheDocument()
  })

  it('searches by file name and shows an empty result', async () => {
    backend()
    const user = userEvent.setup()
    renderPage(<DocumentsPage />)
    await screen.findByRole('link', { name: 'file1.pdf' })

    await user.type(screen.getByLabelText('Search by file name'), 'FILE3')
    expect(screen.getByRole('link', { name: 'file3.pdf' })).toBeInTheDocument()
    expect(screen.queryByRole('link', { name: 'file1.pdf' })).not.toBeInTheDocument()

    await user.clear(screen.getByLabelText('Search by file name'))
    await user.type(screen.getByLabelText('Search by file name'), 'nothing like this')
    expect(screen.getByText('No matches')).toBeInTheDocument()
  })
})

describe('Findings', () => {
  it('keeps guardrail warnings, financial inconsistencies and failed runs in separate sections', async () => {
    backend()
    renderPage(<FindingsPage />)

    const guardrail = await screen.findByRole('region', { name: 'Guardrail warnings (2)' })
    const financial = screen.getByRole('region', { name: 'Financial inconsistencies (1)' })
    const runs = screen.getByRole('region', { name: 'Failed runs (1)' })

    expect(await within(guardrail).findByText('The quoted text was not found on the page.')).toBeInTheDocument()
    expect(within(guardrail).getByText('The document tries to instruct the model.')).toBeInTheDocument()
    expect(within(guardrail).queryByText('The total does not match the lines.')).not.toBeInTheDocument()
    expect(within(financial).getByText('The total does not match the lines.')).toBeInTheDocument()
    expect(within(financial).getByText(/never change the guardrail decision/)).toBeInTheDocument()
    expect(within(runs).getByText('The model call exceeded the time limit.')).toBeInTheDocument()
  })

  it('fetches the details of only the documents whose summary reports findings', async () => {
    const fetchMock = backend()
    renderPage(<FindingsPage />)
    await screen.findByText('The total does not match the lines.')

    // file2 (needs review) and file3 (rejected): not the verified, failed or untouched ones.
    expect(requested(fetchMock).sort()).toEqual([
      'GET /api/documents',
      `GET /api/documents/${docId(2)}/extraction`,
      `GET /api/documents/${docId(3)}/extraction`,
    ])
  })

  it('says when some details could not be loaded', async () => {
    const fetchMock = backend()
    const healthy = fetchMock.getMockImplementation()!
    fetchMock.mockImplementation(async (url: string, init?: RequestInit) =>
      url === `/api/documents/${docId(3)}/extraction` ? json({ detail: 'down' }, 503) : healthy(url, init),
    )
    renderPage(<FindingsPage />)
    expect(await screen.findByRole('alert')).toHaveTextContent('Details of 1 document could not be loaded')
  })

  it('has an empty state', async () => {
    mockBackend({ documents: [doc(1)], extractions: { 1: accepted(1) } })
    renderPage(<FindingsPage />)
    expect(await screen.findByText('No findings')).toBeInTheDocument()
  })
})

describe('Explore', () => {
  it('shows only verified data, never review candidates', async () => {
    mockBackend({
      documents: [doc(1), doc(2)],
      extractions: { 1: accepted(1, extracted({ document_number: 'INV-VERIFIED' })), 2: needsReview(2) },
    })
    renderPage(<ExplorePage />)

    // Linked from both the documents table and the line items table.
    expect(await screen.findAllByRole('link', { name: 'INV-VERIFIED' })).toHaveLength(2)
    expect(screen.queryByText('CAND-1')).not.toBeInTheDocument()
  })

  it('filters by supplier or SKU, and has an empty state without verified data', async () => {
    mockBackend({
      documents: [doc(1), doc(2)],
      extractions: {
        1: accepted(1, extracted({ document_number: 'A-1', supplier: 'Acme GmbH' })),
        2: accepted(2, extracted({ document_number: 'B-1', supplier: 'Borealis AB' })),
      },
    })
    const user = userEvent.setup()
    const { unmount } = renderPage(<ExplorePage />)
    await user.type(await screen.findByLabelText(/Search supplier/), 'borealis')
    expect(screen.getAllByRole('link', { name: 'B-1' }).length).toBeGreaterThan(0)
    expect(screen.queryByRole('link', { name: 'A-1' })).not.toBeInTheDocument()
    unmount()

    mockBackend({ documents: [doc(1)], extractions: { 1: rejected(1) } })
    renderPage(<ExplorePage />)
    expect(await screen.findByText('Nothing verified yet')).toBeInTheDocument()
  })
})

describe('Developer Tools', () => {
  it('Guardrails aggregates check results across documents', async () => {
    backend()
    renderPage(<GuardrailsPage />)

    const injection = (await screen.findByText('security.prompt_injection')).closest('tr')!
    await vi.waitFor(() => expect(within(injection).getAllByRole('cell')[3]).toHaveTextContent('1')) // failed
    expect(screen.getByText('security.prompt_injection:detected')).toBeInTheDocument()
  })

  it('Evaluation totals tokens from stored runs and admits it does not measure accuracy', async () => {
    mockBackend({ documents: [doc(1), doc(2)], extractions: { 1: accepted(1), 2: needsReview(2) } })
    renderPage(<EvaluationPage />)

    const totals = await screen.findByRole('region', { name: 'Totals' })
    expect(within(totals).getByText((2400).toLocaleString())).toBeInTheDocument()
    expect(screen.getByText(/accuracy against ground truth is not measured/i)).toBeInTheDocument()
  })

  it.each([
    ['Guardrails', <GuardrailsPage />, 'No guardrail results'],
    ['Evaluation', <EvaluationPage />, 'No model runs yet'],
  ])('%s has an empty state', async (_name, page, title) => {
    mockBackend({ documents: [doc(5)] })
    renderPage(page)
    expect(await screen.findByText(title)).toBeInTheDocument()
  })
})

describe('AI Assistant', () => {
  it('says it is not connected and offers no way to ask', () => {
    renderPage(<AssistantPage />)
    expect(screen.getByText('The assistant is not connected')).toBeInTheDocument()
    expect(screen.queryByRole('textbox')).not.toBeInTheDocument()
  })
})
