import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, describe, expect, it, vi } from 'vitest'
import App from './App'
import { navItems } from './navigation'

function renderApp(path = '/') {
  return render(
    <MemoryRouter initialEntries={[path]}>
      <App />
    </MemoryRouter>,
  )
}

const healthyBackend = () => vi.fn(async () => new Response(JSON.stringify({ status: 'ok' })))

afterEach(() => vi.unstubAllGlobals())

describe('navigation', () => {
  it.each(navItems)('navigates to $label and shows its empty state', async ({ label }) => {
    vi.stubGlobal('fetch', healthyBackend())
    const user = userEvent.setup()
    renderApp()

    await user.click(navLink(label))

    expect(screen.getByRole('heading', { level: 1, name: label })).toBeInTheDocument()
    expect(screen.getByRole('heading', { level: 2 })).toBeInTheDocument()
    expect(navLink(label)).toHaveAttribute('aria-current', 'page')
  })

  it('renders the matching page for a deep link', () => {
    vi.stubGlobal('fetch', healthyBackend())
    renderApp('/discrepancies')
    expect(screen.getByRole('heading', { level: 1, name: 'Discrepancies' })).toBeInTheDocument()
  })

  it('toggles the mobile navigation', async () => {
    vi.stubGlobal('fetch', healthyBackend())
    const user = userEvent.setup()
    renderApp()

    const toggle = screen.getByRole('button', { name: 'Open navigation' })
    expect(toggle).toHaveAttribute('aria-expanded', 'false')
    await user.click(toggle)
    expect(toggle).toHaveAttribute('aria-expanded', 'true')
    await user.click(navLink('Documents'))
    expect(toggle).toHaveAttribute('aria-expanded', 'false')
  })
})

describe('backend status', () => {
  it('shows checking, then connected', async () => {
    vi.stubGlobal('fetch', healthyBackend())
    renderApp()
    expect(screen.getByRole('status')).toHaveTextContent('Checking API')
    expect(await screen.findByText('API connected')).toBeInTheDocument()
  })

  it('shows an error and recovers on retry', async () => {
    const fetchMock = vi
      .fn()
      .mockRejectedValueOnce(new TypeError('Failed to fetch'))
      .mockResolvedValueOnce(new Response(JSON.stringify({ status: 'ok' })))
    vi.stubGlobal('fetch', fetchMock)
    const user = userEvent.setup()
    renderApp()

    expect(await screen.findByText('API unavailable')).toBeInTheDocument()
    expect(screen.getByText('Cannot reach the backend.')).toBeInTheDocument()

    await user.click(screen.getByRole('button', { name: 'Retry' }))
    expect(await screen.findByText('API connected')).toBeInTheDocument()
  })

  it('reports an invalid response', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => new Response('not json')))
    renderApp()
    expect(await screen.findByText('API unavailable')).toBeInTheDocument()
    expect(screen.getByText(/not valid JSON/)).toBeInTheDocument()
  })
})

function navLink(label: string) {
  return screen.getByRole('link', { name: label })
}
