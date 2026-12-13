import { afterEach, describe, expect, it, vi } from 'vitest'
import { checkHealth, type HealthErrorKind } from './health'

const json = (body: unknown, init?: ResponseInit) => new Response(JSON.stringify(body), init)

function mockFetch(impl: (url: string, init?: RequestInit) => Promise<Response>) {
  const fn = vi.fn(impl)
  vi.stubGlobal('fetch', fn)
  return fn
}

afterEach(() => vi.unstubAllGlobals())

describe('checkHealth', () => {
  it('calls /api/health and resolves when status is ok', async () => {
    const fetchMock = mockFetch(async () => json({ status: 'ok' }))
    await expect(checkHealth()).resolves.toBeUndefined()
    expect(fetchMock.mock.calls[0]?.[0]).toBe('/api/health')
  })

  const failures: [string, () => Promise<Response>, HealthErrorKind][] = [
    ['connection failure', () => Promise.reject(new TypeError('Failed to fetch')), 'network'],
    ['HTTP error', async () => json({}, { status: 500 }), 'http'],
    ['non-JSON body', async () => new Response('<html>', { status: 200 }), 'invalid'],
    ['wrong status value', async () => json({ status: 'degraded' }), 'invalid'],
    ['missing status', async () => json({}), 'invalid'],
    ['non-object body', async () => json(null), 'invalid'],
  ]

  it.each(failures)('rejects on %s', async (_name, impl, kind) => {
    mockFetch(impl)
    await expect(checkHealth()).rejects.toMatchObject({ name: 'HealthError', kind })
  })

  it('rejects with a timeout error when the backend does not answer in time', async () => {
    mockFetch(
      (_url, init) =>
        new Promise((_resolve, reject) => {
          init?.signal?.addEventListener('abort', () => reject(init.signal?.reason))
        }),
    )
    await expect(checkHealth(undefined, 20)).rejects.toMatchObject({ kind: 'timeout' })
  })

  it('rethrows the abort when the caller cancels', async () => {
    mockFetch(
      (_url, init) =>
        new Promise((_resolve, reject) => {
          init?.signal?.addEventListener('abort', () => reject(init.signal?.reason))
        }),
    )
    const controller = new AbortController()
    const result = checkHealth(controller.signal)
    controller.abort()
    await expect(result).rejects.not.toMatchObject({ name: 'HealthError' })
  })
})
